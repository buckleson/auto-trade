"""F-10: desktop/src/main.js `backendEnv` passes only an allowlist of parent env vars to the backend.

Static text scan of main.js (no JS test runner). The ENV_ALLOW regex literal is extracted and evaluated in Python
(fullmatch, IGNORECASE, matching JS `^...$` with the `i` flag). If `node` is on PATH, the real `backendEnv` is also
run under node with a fake parent env (fake values only), else that test skips.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "desktop" / "src" / "main.js"

REQUIRED = ["PATH", "PATHEXT", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT",
            "WINDIR", "COMSPEC", "SYSTEMDRIVE", "LANG", "LANGUAGE", "TZ", "LC_ALL", "LC_CTYPE", "SSL_CERT_FILE",
            "SSL_CERT_DIR"]
WINDOWS_CASING = ["Path", "SystemRoot", "windir", "ComSpec", "SystemDrive", "PathExt", "Temp", "Tmp", "UserProfile",
                  "AppData", "LocalAppData", "lc_all"]
DENIED = ["AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID", "GITHUB_TOKEN", "GH_TOKEN", "NPM_TOKEN", "OPENAI_API_KEY",
          "KAIROS_API_KEY", "KAIROS_BASE_URL", "TYPESAFE_API_KEY", "BYBIT_API_KEY", "BYBIT_API_SECRET",
          "BYBIT_DEMO_API_KEY", "CTB_TRADING_ENABLED", "CTB_EXPLORATION", "CTB_ENV_FILE", "CTB_ALLOW_ANY_HOST",
          "CTB_DEV_CORS", "ctb_trading_enabled", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "ALL_PROXY", "NO_PROXY",
          "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONINSPECT", "LD_PRELOAD", "LD_LIBRARY_PATH",
          "DYLD_INSERT_LIBRARIES", "NODE_OPTIONS", "ELECTRON_RUN_AS_NODE", "REQUESTS_CA_BUNDLE",
          "PATH_EVIL", "XPATH", "MYPATH", "HOMEDIR", "HOME2", "LCX", "LC", "TEMPDIR_X", "TZDATA", "LANGX",
          "SSL_CERT_FILE_X", "SSL_KEYLOGFILE", "PATH\n", " PATH", "PATH ", "", "SSH_AUTH_SOCK", "DISPLAY"]
FIXED = {"CTB_HOME": None, "CTB_HOST": "127.0.0.1", "CTB_PORT": None, "CTB_UI_DIR": None, "CTB_SUPERVISED": "1",
         "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}


@pytest.fixture(scope="module")
def src() -> str:
    return MAIN.read_text(encoding="utf-8")


def _code(src: str) -> str:
    """Drop // line comments and /* */ blocks so commented-out code cannot satisfy a check."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'\\/])//.*$", r"\1", src)


def _block(src: str, start: int) -> str:
    """Text from `start` through the '}' matching the first '{' at or after it."""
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


def _allow_literal(src: str) -> tuple[str, str, str]:
    """(full declaration, pattern body, flags) of `const ENV_ALLOW = /.../flags;`."""
    m = re.search(r"const\s+ENV_ALLOW\s*=\s*/((?:\\.|[^/\\\n])+)/([a-z]*)\s*;", _code(src))
    assert m, "ENV_ALLOW regex literal not found"
    return m.group(0), m.group(1), m.group(2)


def _backend_env_fn(src: str) -> str:
    code = _code(src)
    m = re.search(r"function\s+backendEnv\s*\(", code)
    assert m, "backendEnv not found"
    return _block(code, m.start())


@pytest.fixture(scope="module")
def allow(src):
    _, body, flags = _allow_literal(src)
    assert "i" in flags, "allowlist must be case-insensitive (Windows env names vary in case)"
    assert "g" not in flags and "y" not in flags, "a /g or /y regex keeps lastIndex state across .test() calls"
    assert body.startswith("^(") and body.endswith(")$"), "allowlist must be anchored around one group"
    return re.compile(body, re.IGNORECASE)


def _ok(allow, name: str) -> bool:
    return allow.fullmatch(name) is not None


# ---------------------------------------------------------------- the allowlist itself
@pytest.mark.parametrize("name", REQUIRED)
def test_required_names_pass(allow, name):
    assert _ok(allow, name)


@pytest.mark.parametrize("name", WINDOWS_CASING)
def test_windows_casing_passes(allow, name):
    assert _ok(allow, name)


@pytest.mark.parametrize("name", DENIED)
def test_denied_names_blocked(allow, name):
    assert not _ok(allow, name)


def test_no_app_prefix_or_proxy_in_allowlist(src):
    _, body, _ = _allow_literal(src)
    alts = body[2:-2].split("|")
    for a in alts:
        assert not re.match(r"(?i)(CTB_|BYBIT_|KAIROS_|TYPESAFE_|PYTHON|AWS|GITHUB|NODE|ELECTRON|LD_|DYLD)", a), a
        assert "PROXY" not in a.upper(), a
    wild = [a for a in alts if any(c in a for c in ".*+?[]{}\\")]
    assert wild == ["LC_.*"], f"only LC_* may be a pattern, got {wild}"


def test_lc_wildcard_cannot_smuggle_app_vars(allow):
    # LC_ prefix is the only wildcard; it must not admit names that merely contain an allowed word
    assert _ok(allow, "LC_MESSAGES")
    assert not _ok(allow, "XLC_ALL")
    assert not _ok(allow, "KAIROS_LC_X")


# ---------------------------------------------------------------- backendEnv uses it
def test_backend_env_filters_through_allowlist(src):
    fn = _backend_env_fn(src)
    assert re.search(r"ENV_ALLOW\.test\(\s*k\s*\)", fn), "loop must test each name against ENV_ALLOW"
    assert "process.env" in fn
    # the old deny-regex is gone (it let every other secret through)
    assert not re.search(r"!\s*/\^\(CTB_", fn)
    assert not re.search(r"\.\.\.\s*process\.env", fn), "must not spread the whole parent env"


def test_backend_env_is_used_for_spawn(src):
    code = _code(src)
    assert re.search(r"spawn\([^;]*env:\s*backendEnv\(", code)
    for m in re.finditer(r"\benv\s*:", code):
        tail = code[m.end():m.end() + 40].lstrip()
        assert tail.startswith("backendEnv(") or tail.startswith("{"), f"unexpected env source: {tail!r}"
    assert not re.search(r"env\s*:\s*process\.env", code)
    # every spawn (the backend launcher) gets the filtered env; execFile("taskkill") is the only other launcher
    launches = re.findall(r"\b(?:spawn|fork)(?:Sync)?\s*\(", code)
    assert len(launches) == len(re.findall(r"env\s*:\s*backendEnv\(", code)), launches


@pytest.mark.parametrize("key,value", list(FIXED.items()))
def test_fixed_overrides_kept_after_spread(src, key, value):
    fn = _backend_env_fn(src)
    m = re.search(r"return\s*\{\s*\.\.\.env\s*,(.*?)\}\s*;", fn, flags=re.S)
    assert m, "return must spread the filtered env first, then the fixed overrides"
    tail = m.group(1)
    km = re.search(rf"\b{key}\s*:\s*([^,}}]+)", tail)
    assert km, f"{key} missing from fixed overrides"
    if value is not None:
        assert km.group(1).strip() == json.dumps(value), f"{key} changed: {km.group(1).strip()}"


# ---------------------------------------------------------------- optional: the real function under node
def test_real_backend_env_under_node(tmp_path, src, allow):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not on PATH")
    decl, _, _ = _allow_literal(src)
    script = tmp_path / "probe.js"
    script.write_text(
        'const HOME = "/fake/app-home";\n' + decl + "\n" + _backend_env_fn(src) + "\n"
        'process.stdout.write(JSON.stringify(backendEnv(8801, "/fake/ui")));\n', encoding="utf-8")
    # Real parent env so node itself runs (PATH, SYSTEMROOT, ...); only harmless fake secrets are added.
    # Loader-injection names (LD_PRELOAD, DYLD_*) are covered statically by test_denied_names_blocked, because
    # dyld/ld.so would honour them in the real node process.
    fakes = {"AWS_SECRET_ACCESS_KEY": "fake", "GITHUB_TOKEN": "fake", "KAIROS_API_KEY": "fake",
             "HTTPS_PROXY": "http://fake", "OPENAI_API_KEY": "fake", "BYBIT_API_SECRET": "fake",
             "CTB_TRADING_ENABLED": "fake"}
    overrides = {"LC_ALL": "C.UTF-8", "TZ": "UTC", "CTB_HOST": "0.0.0.0", "CTB_HOME": "/attacker",
                 "PYTHONIOENCODING": "latin-1"}
    parent = dict(os.environ)
    parent.update(fakes)
    parent.update(overrides)
    win = sys.platform == "win32"
    norm = (lambda k: k.upper()) if win else (lambda k: k)
    r = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60, cwd=str(tmp_path), env=parent)
    assert r.returncode == 0, r.stderr
    child = json.loads(r.stdout)
    child_n = {norm(k): v for k, v in child.items()}
    parent_n = {norm(k): v for k, v in parent.items()}
    assert "PATH" in parent_n, "test needs a real PATH"
    for n in ("PATH", "LC_ALL", "TZ"):
        assert child_n.get(n) == parent_n[n], n
    if win:
        assert child_n.get("SYSTEMROOT") == parent_n["SYSTEMROOT"]
    for n in fakes:
        assert norm(n) not in child_n, n
    leaked = sorted(k for k in child if not _ok(allow, k) and norm(k) not in {norm(f) for f in FIXED})
    assert leaked == [], leaked
    assert child_n["CTB_HOST"] == "127.0.0.1"
    assert child_n["CTB_HOME"] == "/fake/app-home"
    assert child_n["CTB_PORT"] == "8801" and child_n["CTB_UI_DIR"] == "/fake/ui"
    assert child_n["PYTHONIOENCODING"] == "utf-8"
    assert set(child_n) <= {norm(k) for k in parent} | {norm(k) for k in FIXED}
