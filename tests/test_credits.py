"""Built-by-buckleson credits (2b15bec). Static, offline, stdlib only.

Pins the owner credit in README, site footer, package metadata, the Electron About panel and the web status line; the
About credits name no original author (589a812 removed those outside LICENSE); the credit change adds no external host
beyond github.com/buckleson; LICENSE stays byte for byte (LF-normalised).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

# Duplicated from tests/test_branding.py (tests/ is not a package): needles built from parts, LICENSE digest.
OLD_RE = re.compile("cali" + "brain|zades" + "coxp", re.I)
LICENSE_SHA256 = "625e098ae2bae7440e4747dddea0216ef57c827be5ed926d91349f340f56397e"


def _lf_sha256(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


ROOT = Path(__file__).resolve().parents[1]
BASE = "2b15bec~1"
OWNER_URL = "https://github.com/buckleson"
REPO_URL = OWNER_URL + "/auto-trade"
TOUCHED = ["README.md", "desktop/package.json", "desktop/src/main.js", "site/index.html",
           "web-next/components/TopBar.tsx", "web-next/package.json"]
URL_RE = re.compile(r"\b(?:https?|wss?)://[^\s)\]>\"'`<]+", re.I)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _git(*args: str) -> str | None:
    if not shutil.which("git") or not (ROOT / ".git").exists():
        return None
    try:
        r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _host(url: str) -> str:
    return url.split("://", 1)[1].split("/", 1)[0].rsplit("@", 1)[-1].split(":", 1)[0].lower().rstrip(".")


def _urls(text: str) -> set[str]:
    return {u.rstrip(".,;") for u in URL_RE.findall(text)}


def _new_foreign_urls(before: str, after: str) -> list[str]:
    """URLs in `after` whose host was not in `before`, or new github.com URLs outside github.com/buckleson."""
    old_hosts = {_host(u) for u in _urls(before)}
    old_urls = _urls(before)
    bad = []
    for u in sorted(_urls(after) - old_urls):
        h = _host(u)
        if h == "github.com":
            if not re.match(r"https://github\.com/buckleson(?:[/?#]|$)", u):
                bad.append(u)
        elif h not in old_hosts:
            bad.append(u)
    return bad


# ================================================================= README
def test_readme_built_by_near_top():
    top = _read("README.md").splitlines()[:40]
    hits = [ln for ln in top if "Built by" in ln and "github.com/buckleson" in ln]
    assert len(hits) == 1, hits
    assert re.search(r'Built by <a href="https://github\.com/buckleson">buckleson</a>', hits[0]), hits[0]


# ================================================================= site footer
def test_site_footer_built_by():
    site = _read("site/index.html")
    m = re.search(r"<footer\b[^>]*>(.*?)</footer>", site, re.S | re.I)
    assert m, "no <footer> in site/index.html"
    assert re.search(r'Built by\s*<a\s+href="https://github\.com/buckleson"\s*>\s*buckleson\s*</a>', m.group(1)), \
        m.group(1)[:400]


# ================================================================= package metadata
def test_desktop_package_author_and_copyright():
    pkg = json.loads(_read("desktop/package.json"))
    assert pkg["author"] == "buckleson"
    cp = pkg.get("build", {}).get("copyright")
    assert isinstance(cp, str) and "2026 buckleson" in cp, (
        f"build.copyright={cp!r} (top-level copyright={pkg.get('copyright')!r}; electron-builder reads build.copyright)")


def test_web_next_package_author():
    assert json.loads(_read("web-next/package.json"))["author"] == "buckleson"


# ================================================================= Electron About panel
def _about_call(src: str) -> tuple[int, str]:
    calls = [m for m in re.finditer(r"\bapp\.setAboutPanelOptions\s*\(", src)]
    assert len(calls) == 1, f"expected one app.setAboutPanelOptions call, found {len(calls)}"
    start = calls[0].end()
    depth, i = 1, start
    while depth and i < len(src):
        depth += {"(": 1, ")": -1}.get(src[i], 0)
        i += 1
    assert depth == 0, "unbalanced setAboutPanelOptions call"
    return calls[0].start(), src[start:i - 1]


def test_main_js_about_panel_options():
    _, body = _about_call(_read("desktop/src/main.js"))
    assert re.search(r"\bcopyright\s*:\s*[\"']Built by buckleson[\"']", body), body
    assert not OLD_RE.search(body), body
    for u in _urls(body):
        assert u == REPO_URL or u.startswith(OWNER_URL + "/"), u


def test_main_js_about_credits_name_no_original_author():
    _, body = _about_call(_read("desktop/src/main.js"))
    credits = re.findall(r"\bcredits\s*:\s*[\"'`]([^\"'`]*)[\"'`]", body)
    assert len(credits) <= 1, credits
    for c in credits:
        assert not OLD_RE.search(c), c
        assert not re.search(r"derived from|upstream|fork(?:ed)? of", c, re.I), c


def test_main_js_about_panel_set_before_ready():
    src = _read("desktop/src/main.js")
    pos, _ = _about_call(src)
    ready = [m.start() for m in re.finditer(r"\bapp\.whenReady\s*\(|\bapp\.on\(\s*[\"']ready[\"']", src)]
    assert ready, "no ready handler found"
    assert pos < min(ready)
    # top level, not inside a function body: the line starts at column 0
    assert src.rfind("\n", 0, pos) == pos - 1


def test_about_call_helper_selftest():
    pos, body = _about_call('x();\napp.setAboutPanelOptions({ a: f(1), b: "x" });\napp.whenReady();')
    assert body == '{ a: f(1), b: "x" }' and pos == 5
    with pytest.raises(AssertionError):
        _about_call("app.setAboutPanelOptions({});app.setAboutPanelOptions({});")
    with pytest.raises(AssertionError):
        _about_call("app.whenReady();")


# ================================================================= web status line
def test_topbar_links_repo_safely():
    src = _read("web-next/components/TopBar.tsx")
    tags = [m.group(0) for m in re.finditer(r"<a\b[^>]*>", src) if re.search(
        r'href\s*=\s*[{"\']*\s*["\']https://github\.com/buckleson/auto-trade["\']', m.group(0))]
    assert tags, "no <a> linking to https://github.com/buckleson/auto-trade in TopBar.tsx"
    for t in tags:
        if re.search(r"\btarget\s*=", t):
            assert re.search(r'\btarget\s*=\s*["\']_blank["\']', t), t
            rel = re.search(r'\brel\s*=\s*["\']([^"\']*)["\']', t)
            assert rel and "noopener" in rel.group(1).split(), t


# ================================================================= no new external hosts
@pytest.mark.parametrize("rel", TOUCHED)
def test_touched_file_adds_no_foreign_host(rel):
    before = _git("show", f"{BASE}:{rel}")
    if before is None:
        pytest.skip(f"git or commit {BASE} not available")
    assert _new_foreign_urls(before, _read(rel)) == []


def test_foreign_url_helper_selftest():
    before = "see https://img.shields.io/x and https://github.com/buckleson/auto-trade"
    assert _new_foreign_urls(before, before + " https://github.com/buckleson") == []
    assert _new_foreign_urls(before, before + " https://img.shields.io/y") == []  # existing host
    assert _new_foreign_urls(before, before + " https://evil.example/x") == ["https://evil.example/x"]
    assert _new_foreign_urls(before, before + " https://github.com/someone-else") == ["https://github.com/someone-else"]
    assert _new_foreign_urls(before, " https://github.com/bucklesonx") == ["https://github.com/bucklesonx"]
    assert _new_foreign_urls(before, " https://github.com.evil.example/buckleson") == [
        "https://github.com.evil.example/buckleson"]


# ================================================================= LICENSE
def test_license_unchanged():
    assert _lf_sha256((ROOT / "LICENSE").read_bytes()) == LICENSE_SHA256
