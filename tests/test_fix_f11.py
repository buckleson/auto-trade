"""F-11: desktop/src/main.js `openLog` tightens the log dir (0700) and log files (0600) after creation.

Static text scan (no JS test runner). Each of the three chmodSync calls must sit inside a `try` block and inside a
win32 guard (an `if` whose condition excludes Windows, directly or through a const defined from process.platform).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "desktop" / "src" / "main.js"

CALLS = {
    "dir": r"LOG_DIR\s*,\s*0o700",
    "file": r"LOG_FILE\s*,\s*0o600",
    "rotated": r"LOG_FILE\s*\+\s*[\"']\.1[\"']\s*,\s*0o600",
}


def _code(src: str) -> str:
    """Drop // line comments and /* */ blocks so commented-out code cannot satisfy a check."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'\\/])//.*$", r"\1", src)


def _block(src: str, start: int) -> str:
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[start:j + 1]
    raise AssertionError("unbalanced braces")


@pytest.fixture(scope="module")
def code() -> str:
    return _code(MAIN.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def open_log(code) -> str:
    m = re.search(r"function\s+openLog\s*\(", code)
    assert m, "openLog not found"
    return _block(code, m.start())


def _openers(text: str, pos: int) -> list[int]:
    """Positions of the '{' of every block enclosing `pos` (innermost last)."""
    stack: list[int] = []
    for i, c in enumerate(text[:pos]):
        if c == "{":
            stack.append(i)
        elif c == "}" and stack:
            stack.pop()
    return stack


def _head(text: str, brace: int) -> str:
    """The statement head before a '{' (e.g. `try`, `if (posix)`), whitespace-normalised."""
    before = text[:brace]
    cut = max(before.rfind(";"), before.rfind("{"), before.rfind("}"))
    return re.sub(r"\s+", " ", before[cut + 1:]).strip()


def _win_guard_names(code: str) -> tuple[set[str], set[str]]:
    """(names meaning 'not Windows', names meaning 'is Windows') from const declarations."""
    not_win, is_win = set(), set()
    for m in re.finditer(r"const\s+([A-Za-z_$][\w$]*)\s*=\s*process\.platform\s*(!==?|===?)\s*[\"']win32[\"']\s*;",
                         code):
        (not_win if m.group(2).startswith("!") else is_win).add(m.group(1))
    return not_win, is_win


def _is_posix_condition(cond: str, not_win: set[str], is_win: set[str]) -> bool:
    cond = cond.strip()
    if re.fullmatch(r"process\.platform\s*!==?\s*[\"']win32[\"']", cond):
        return True
    if cond in not_win:
        return True
    m = re.fullmatch(r"!\s*([A-Za-z_$][\w$]*)", cond)
    return bool(m and m.group(1) in is_win)


def _find_call(open_log: str, key: str) -> re.Match:
    ms = list(re.finditer(r"fs\.chmodSync\(\s*" + CALLS[key] + r"\s*\)", open_log))
    assert len(ms) == 1, f"expected exactly one chmodSync for {key}, got {len(ms)}"
    return ms[0]


@pytest.mark.parametrize("key", list(CALLS))
def test_chmod_present_once(open_log, key):
    _find_call(open_log, key)


def test_exactly_three_chmod_calls(open_log):
    assert len(re.findall(r"chmodSync\(", open_log)) == 3


@pytest.mark.parametrize("key", list(CALLS))
def test_chmod_inside_try(open_log, key):
    m = _find_call(open_log, key)
    heads = [_head(open_log, b) for b in _openers(open_log, m.start())]
    assert heads and heads[-1] == "try", f"{key}: innermost block must be try, got {heads[-1:]}"


@pytest.mark.parametrize("key", list(CALLS))
def test_chmod_inside_win32_guard(code, open_log, key):
    not_win, is_win = _win_guard_names(code)
    m = _find_call(open_log, key)
    guarded = False
    for b in _openers(open_log, m.start()):
        h = re.fullmatch(r"if \((.*)\)", _head(open_log, b))
        if h and _is_posix_condition(h.group(1), not_win, is_win):
            guarded = True
    assert guarded, f"{key}: chmodSync must sit inside an `if` that excludes win32"


@pytest.mark.parametrize("key", list(CALLS))
def test_chmod_errors_are_swallowed(open_log, key):
    m = _find_call(open_log, key)
    tail = open_log[m.end():m.end() + 80]
    assert re.match(r"\s*;?\s*\}\s*catch\s*(\(\s*\w*\s*\))?\s*\{\s*\}", tail), tail


def test_order_after_creation(open_log):
    mk = open_log.index("mkdirSync(LOG_DIR")
    ren = open_log.index("renameSync(LOG_FILE")
    ws = open_log.index("createWriteStream(LOG_FILE")
    assert _find_call(open_log, "dir").start() > mk
    assert ren < _find_call(open_log, "rotated").start() < ws
    assert _find_call(open_log, "file").start() > ws


def test_creation_modes_still_present(open_log):
    assert re.search(r"mkdirSync\(\s*LOG_DIR\s*,\s*\{[^}]*mode:\s*0o700", open_log)
    assert re.search(r"createWriteStream\(\s*LOG_FILE\s*,\s*\{[^}]*mode:\s*0o600", open_log)


def test_guard_helpers_reject_wrong_conditions():
    not_win, is_win = {"posix"}, {"IS_WIN"}
    assert _is_posix_condition('process.platform !== "win32"', not_win, is_win)
    assert _is_posix_condition("posix", not_win, is_win)
    assert _is_posix_condition("!IS_WIN", not_win, is_win)
    assert not _is_posix_condition('process.platform === "win32"', not_win, is_win)
    assert not _is_posix_condition("IS_WIN", not_win, is_win)
    assert not _is_posix_condition("!posix", not_win, is_win)
    assert not _is_posix_condition("true", not_win, is_win)


def test_guard_scan_rejects_unguarded_snippet():
    snippet = 'function openLog() {\n  try { fs.chmodSync(LOG_DIR, 0o700); } catch { }\n}'
    m = re.search(r"fs\.chmodSync", snippet)
    heads = [_head(snippet, b) for b in _openers(snippet, m.start())]
    assert heads == ["function openLog()", "try"]
    assert not any(re.fullmatch(r"if \((.*)\)", h) for h in heads)
