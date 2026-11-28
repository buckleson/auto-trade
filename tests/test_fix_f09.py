"""F-09: Electron shell hardening, checked by static text scan of desktop/src/main.js (no JS test runner)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "desktop" / "src" / "main.js"


@pytest.fixture(scope="module")
def src() -> str:
    return MAIN.read_text(encoding="utf-8")


def _code(src: str) -> str:
    """Drop // line comments and /* */ blocks so commented-out code cannot satisfy a check."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'\\])//.*$", r"\1", src)


def _call_args(src: str, start: int) -> str:
    """Text between the '(' at or after `start` and its matching ')'."""
    i = src.index("(", start)
    depth = 0
    for j in range(i, len(src)):
        c = src[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[i + 1:j]
    raise AssertionError("unbalanced parentheses")


GUARDED_DEVTOOLS = [
    # ...(app.isPackaged ? [] : [{ role: "toggleDevTools" }])
    r"app\.isPackaged\s*\?\s*\[\s*\]\s*:\s*\[\s*\{\s*role:\s*[\"']toggleDevTools[\"']\s*\}\s*\]",
    # ...(!app.isPackaged ? [{ role: "toggleDevTools" }] : [])
    r"!\s*app\.isPackaged\s*\?\s*\[\s*\{\s*role:\s*[\"']toggleDevTools[\"']\s*\}\s*\]\s*:\s*\[\s*\]",
    # ...(!app.isPackaged && [{ ... }] || [])   (any && form)
    r"!\s*app\.isPackaged\s*&&\s*\[?\s*\{\s*role:\s*[\"']toggleDevTools[\"']",
]


def test_toggle_devtools_only_when_unpackaged(src):
    code = _code(src)
    total = len(re.findall(r"toggleDevTools", code))
    assert total >= 1, "unpackaged builds should still offer DevTools"
    guarded = sum(len(re.findall(p, code)) for p in GUARDED_DEVTOOLS)
    assert guarded == total, "every toggleDevTools must sit inside an app.isPackaged guard"


def test_no_other_devtools_openers(src):
    code = _code(src)
    for m in re.finditer(r"openDevTools\s*\(", code):
        before = code[max(0, m.start() - 200):m.start()]
        assert "isPackaged" in before, "openDevTools must be guarded by !app.isPackaged"
    assert not re.search(r"devTools\s*:\s*true", code)


def test_permission_check_handler_denies(src):
    code = _code(src)
    assert re.search(r"session\.defaultSession\.setPermissionCheckHandler\(\s*\([^)]*\)\s*=>\s*false\s*\)", code)


def test_permission_request_handler_still_denies(src):
    code = _code(src)
    m = re.search(r"session\.defaultSession\.setPermissionRequestHandler\(", code)
    assert m, "setPermissionRequestHandler must stay"
    args = _call_args(code, m.start())
    assert re.search(r"cb\(\s*false\s*\)|callback\(\s*false\s*\)", args)
    assert not re.search(r"\(\s*true\s*\)", args)


def test_permission_handlers_registered_before_window(src):
    code = _code(src)
    req = code.index("setPermissionRequestHandler")
    chk = code.index("setPermissionCheckHandler")
    win = code.index("createWindow();", code.index("app.whenReady"))
    assert req < win and chk < win


def test_will_redirect_uses_same_guard_as_will_navigate(src):
    code = _code(src)
    nav = [m for m in re.finditer(r"\.on\(\s*[\"']will-navigate[\"']\s*,", code)]
    red = [m for m in re.finditer(r"\.on\(\s*[\"']will-redirect[\"']\s*,", code)]
    assert len(nav) == 1 and len(red) == 1
    na = re.sub(r"\s+", " ", _call_args(code, nav[0].start())).split(",", 1)[1].strip()
    ra = re.sub(r"\s+", " ", _call_args(code, red[0].start())).split(",", 1)[1].strip()
    assert na == ra, "will-redirect must run the same handler body as will-navigate"
    if re.fullmatch(r"[A-Za-z_$][\w$]*", na):
        m = re.search(rf"const\s+{re.escape(na)}\s*=\s*\(([^)]*)\)\s*=>\s*\{{(.*?)\n\s*\}};", code, re.S)
        assert m, f"handler {na} not found"
        body = m.group(2)
    else:
        body = na
    assert "isAppUrl(url)" in body and "preventDefault()" in body and "openExternal(url)" in body


def test_window_open_handler_denies(src):
    code = _code(src)
    m = re.search(r"setWindowOpenHandler\(", code)
    assert m
    assert re.search(r"action:\s*[\"']deny[\"']", _call_args(code, m.start()))


def test_open_external_still_restricted_to_http_https(src):
    code = _code(src)
    m = re.search(r"function openExternal\(url\)\s*\{(.*?)\n\}", code, re.S)
    assert m
    assert re.search(r"/\^https\?:\\/\\//i\.test\(url\)", m.group(1))
    assert "!isAppUrl(url)" in m.group(1)


@pytest.mark.parametrize("pref,value", [("contextIsolation", "true"), ("nodeIntegration", "false"), ("sandbox", "true")])
def test_web_preferences_regression(src, pref, value):
    code = _code(src)
    m = re.search(r"webPreferences:\s*\{(.*?)\}", code, re.S)
    assert m
    assert re.search(rf"\b{pref}:\s*{value}\b", m.group(1))


@pytest.mark.parametrize("bad", [r"webSecurity:\s*false", r"allowRunningInsecureContent:\s*true",
                                 r"nodeIntegrationInSubFrames:\s*true", r"nodeIntegrationInWorker:\s*true",
                                 r"enableRemoteModule:\s*true", r"experimentalFeatures:\s*true"])
def test_no_weakening_web_preferences(src, bad):
    assert not re.search(bad, _code(src))


def test_is_app_url_pins_loopback_and_port(src):
    code = _code(src)
    m = re.search(r"function isAppUrl\(url\)\s*\{(.*?)\n\}", code, re.S)
    assert m
    assert 'u.hostname === "127.0.0.1"' in m.group(1) and "Number(u.port) === port" in m.group(1)


@pytest.mark.xfail(strict=False, reason="F-09 item (4) is optional (B2-1): calibrain:// actions are not gated on splashShown")
def test_optional_splash_actions_only_while_splash_shown(src):
    code = _code(src)
    m = re.search(r"function splashAction\([^)]*\)\s*\{(.*?)\n\}", code, re.S)
    gated_fn = bool(m and "splashShown" in m.group(1))
    gated_nav = bool(re.search(r"calibrain://[^\n]*splashShown|splashShown[^\n]*calibrain://", code))
    assert gated_fn or gated_nav
