"""G3-7: white-label checks (ADR-003). Static, offline, stdlib only.

The repo walk uses `git ls-files` when git and a work tree are available (tracked files only), else an os.walk that
skips .git/.venv-test/.claude/node_modules and build output. This file is the only test file allowed to name the old
brand; it builds the needles from parts so a plain-text grep of the repo still finds them only here and in the
allowed places.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
THIS = Path(__file__).resolve().relative_to(ROOT).as_posix()

OLD = ("cali" + "brain", "zades" + "coxp")
OLD_RE = re.compile("|".join(OLD), re.I)
OLD_BYTES = re.compile("|".join(OLD).encode(), re.I)

# sha256 of LICENSE, byte-identical to `git show 34be114:LICENSE` (verified with sha256sum before G3-7).
LICENSE_SHA256 = "625e098ae2bae7440e4747dddea0216ef57c827be5ed926d91349f340f56397e"

SKIP_DIRS = {".git", ".venv-test", ".venv", ".claude", "node_modules", "__pycache__", ".next", "out", "dist",
             "backend-dist", ".pytest_cache"}
LOCK_NAMES = {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock",
              "uv.lock"}


def _git_files() -> list[str] | None:
    if not shutil.which("git") or not (ROOT / ".git").exists():
        return None
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def _walk_files() -> list[str]:
    files = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            files.append((Path(dirpath) / f).relative_to(ROOT).as_posix())
    return files


@pytest.fixture(scope="module")
def repo_files() -> list[str]:
    files = _git_files()
    if files is None:
        files = _walk_files()
    files = [f for f in files if (ROOT / f).is_file()]  # deleted-but-tracked paths are skipped
    assert len(files) > 20, "repo walk found too few files"
    return sorted(files)


def _allowed(rel: str) -> bool:
    """Whole files that may name the old brand: LICENSE, this test, lockfiles, generated web-next/public/coin-* icons."""
    name = rel.rsplit("/", 1)[-1]
    return (rel == "LICENSE" or rel == THIS or name in LOCK_NAMES or name.endswith("-lock.json")
            or (rel.startswith("web-next/public/") and name.startswith("coin-")))


# ================================================================= (1) no old brand outside the allowed places
# The owner removed the original author details everywhere except LICENSE (589a812). What remains after that scrub
# (checked with `git grep -il`) is two historical lines in docs/auto-trade/TESTRUN.md: the local checkout path, whose
# directory still carries the old name, and an old G3-7 note. Each pattern may match at most one line in its file, and
# only in docs/auto-trade/; README, site, desktop, ctb, web-next, .github and .env.example must be fully clean.
ALLOWED_LINES = [
    ("docs/auto-trade/TESTRUN.md", re.compile(r"cd /\S+/" + OLD[0] + r"-harness")),
    ("docs/auto-trade/TESTRUN.md", re.compile(re.escape(
        "itself, and exactly one README line starting `auto trade is derived from " + OLD[0]
        + "-harness` and containing `MIT`."))),
]
MUST_BE_CLEAN = ("README.md", "site/", "desktop/", "ctb/", "web-next/", ".github/", ".env.example")


def _old_brand_hits(rel: str, data: bytes) -> list[str]:
    """Old-brand matches in one file that no file or line exemption covers."""
    if _allowed(rel) or not OLD_BYTES.search(data):
        return []
    pats = [pat for r, pat in ALLOWED_LINES if r == rel and rel.startswith("docs/auto-trade/")]
    used: set[int] = set()
    hits, exempt = [], 0
    for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        if not OLD_RE.search(line):
            continue
        k = next((j for j, pat in enumerate(pats) if j not in used and pat.fullmatch(line.strip())), None)
        if k is not None:
            used.add(k)
            exempt += 1
            continue
        hits.append(f"{rel}:{i}: {line.strip()[:120]}")
    if not hits and not exempt:
        hits.append(f"{rel}: (binary match)")
    return hits


def test_no_old_brand_outside_allowed_places(repo_files):
    hits = []
    for rel in repo_files:
        hits += _old_brand_hits(rel, (ROOT / rel).read_bytes())
    assert hits == [], "old brand found:\n" + "\n".join(hits)


def test_product_surfaces_fully_clean(repo_files):
    bad = [rel for rel in repo_files if rel.startswith(MUST_BE_CLEAN) and not _allowed(rel)
           and OLD_BYTES.search((ROOT / rel).read_bytes())]
    assert bad == []


def test_readme_has_no_old_brand():
    assert not OLD_RE.search((ROOT / "README.md").read_text(encoding="utf-8"))


def test_old_brand_scan_selftest():
    """Negative self-test: line exemptions are exact, once per file, docs/auto-trade/TESTRUN.md only."""
    rel = "docs/auto-trade/TESTRUN.md"
    cd = "cd /home/u/auto-trade/" + OLD[0] + "-harness"
    assert _old_brand_hits(rel, f"x\n{cd}\n".encode()) == []
    assert _old_brand_hits(rel, f"{cd}\n{cd}\n".encode())  # a second copy fails
    assert _old_brand_hits(rel, f"{cd} && rm -rf /\n".encode())  # extra text on the line fails
    assert _old_brand_hits(rel, ("see " + OLD[1] + "\n").encode())
    assert _old_brand_hits("docs/auto-trade/ADR.md", cd.encode())  # same line, other doc
    for other in ("README.md", "site/index.html", "desktop/src/main.js", "ctb/server.py", "web-next/app/layout.tsx",
                  ".github/workflows/ci.yml", ".env.example", "tests/test_fix_f09.py",
                  "web-next/public/auto-trade-mark.svg", "docs/brand/auto-trade-icon.svg"):
        assert _old_brand_hits(other, cd.encode()), other
        assert _old_brand_hits(other, ("credits: \"Derived from " + OLD[0].upper() + " by " + OLD[1] + "\"").encode())
    assert _old_brand_hits("docs/brand/x.png", b"\x00" + OLD[1].encode() + b"\x00")
    assert _old_brand_hits("LICENSE", OLD[1].encode()) == []
    assert _old_brand_hits("web-next/package-lock.json", OLD[0].encode()) == []
    assert _old_brand_hits("web-next/public/coin-BTC.svg", OLD[0].encode()) == []


def test_no_tracked_file_name_contains_old_brand(repo_files):
    bad = [f for f in repo_files if OLD_RE.search(f)]
    assert bad == []


def test_allowlist_is_not_too_broad():
    """Self-check: the exemptions must not swallow source or docs files."""
    for rel in ("README.md", "ctb/server.py", "desktop/src/main.js", "desktop/package.json", "web-next/package.json",
                "site/index.html", "docs/brand/auto-trade-icon.svg", "tests/test_fix_f09.py", "tests/test_credits.py",
                "docs/auto-trade/ADR.md", "docs/auto-trade/TESTRUN.md", "web-next/public/auto-trade-mark.svg",
                ".env.example", ".github/workflows/ci.yml"):
        assert not _allowed(rel), rel
    assert _allowed("web-next/package-lock.json") and _allowed("LICENSE") and _allowed("web-next/public/coin-BTC.png")


# ================================================================= (2) LICENSE kept byte for byte
def _lf_sha256(data: bytes) -> str:
    """sha256 with CRLF normalised to LF (Windows checkouts convert LICENSE line endings)."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def test_license_sha256_unchanged():
    assert _lf_sha256((ROOT / "LICENSE").read_bytes()) == LICENSE_SHA256


def test_license_hash_selftest():
    data = (ROOT / "LICENSE").read_bytes().replace(b"\r\n", b"\n")
    assert _lf_sha256(data.replace(b"\n", b"\r\n")) == _lf_sha256(data)  # CRLF checkout still matches
    assert _lf_sha256(data + b" ") != LICENSE_SHA256  # a real content change still fails
    assert _lf_sha256(data.replace(b"a", b"b", 1)) != LICENSE_SHA256


def test_license_still_names_original_authors():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT" in text and OLD[1] in text and OLD[0].title() + " Harness contributors" in text


# ================================================================= (3) health handshake id, both sides
def _server_health_app() -> str:
    src = (ROOT / "ctb" / "server.py").read_text(encoding="utf-8")
    m = re.search(r"@routes\.get\(\s*[\"']/api/health[\"']\s*\)(.*?)(?=\n\s*@routes\.|\Z)", src, re.S)
    assert m, "/api/health handler not found"
    ids = re.findall(r"[\"']app[\"']\s*:\s*[\"']([^\"']+)[\"']", m.group(1))
    assert len(ids) == 1, ids
    return ids[0]


def _desktop_health_app() -> str:
    src = (ROOT / "desktop" / "src" / "main.js").read_text(encoding="utf-8")
    ids = re.findall(r"\.app\s*===?\s*[\"']([^\"']+)[\"']", src)
    assert len(ids) == 1, ids
    assert "/api/health" in src
    return ids[0]


def test_health_app_id_matches_on_both_sides():
    server, desktop = _server_health_app(), _desktop_health_app()
    assert server == desktop
    assert server == "auto-trade"


# ================================================================= (4) docs/brand and docs/media references exist
def _referenced_doc_assets() -> set[str]:
    refs: set[str] = set()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    refs |= set(re.findall(r"docs/(?:brand|media)/[^\s\"'()<>?#]+", readme))
    site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    refs |= set(re.findall(r"docs/(?:brand|media)/[^\s\"'()<>?#]+", site))
    # the site is deployed with docs/media and docs/brand copied next to it, so `media/x` == docs/media/x
    for m in re.finditer(r"(?:[\"'(]|github\.io/auto-trade/)((?:brand|media)/[^\s\"'()<>?#]+)", site):
        refs.add("docs/" + m.group(1))
    return refs


def test_brand_and_media_references_exist():
    refs = _referenced_doc_assets()
    assert any(r.startswith("docs/brand/") for r in refs), refs
    assert any(r.startswith("docs/media/") for r in refs), refs
    missing = sorted(r for r in refs if not (ROOT / r).is_file())
    assert missing == []


def test_site_urls_point_at_new_repo():
    site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    assert "buckleson.github.io/auto-trade" in site or "buckleson/auto-trade" in site


# ================================================================= (5) desktop package and URL scheme
@pytest.fixture(scope="module")
def desktop_pkg() -> dict:
    return json.loads((ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))


def test_desktop_package_metadata(desktop_pkg):
    b = desktop_pkg["build"]
    assert desktop_pkg["name"] == "auto-trade"
    assert desktop_pkg["productName"] == "auto trade"
    assert b["appId"] == "dev.autotrade.app"
    assert b.get("productName", "auto trade") == "auto trade"
    assert re.fullmatch(r"auto-trade-\$\{os\}-\$\{arch\}\.\$\{ext\}", b["artifactName"]), b["artifactName"]
    assert "auto trade" in b["dmg"]["title"]
    assert b["nsis"]["shortcutName"] == "auto trade"


def test_site_download_names_match_artifact_name(desktop_pkg):
    site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    files = re.findall(r"file:\s*\"([^\"]+)\"", site)
    assert files, "no BUILDS file names in site/index.html"
    for f in files:
        assert re.fullmatch(r"auto-trade-(mac|win)-(arm64|x64)\.(dmg|exe)", f), f


@pytest.mark.parametrize("rel", ["desktop/src/main.js", "desktop/src/splash.html"])
def test_url_scheme_is_autotrade(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert "autotrade://" in text
    assert not re.search(OLD[0] + r"[\w-]*://", text, re.I)


# ================================================================= (6) web-next and lockfiles
@pytest.mark.parametrize("pkg", ["desktop", "web-next"])
def test_package_and_lockfile_root_names(pkg):
    p = json.loads((ROOT / pkg / "package.json").read_text(encoding="utf-8"))
    assert p["name"] == "auto-trade"
    lock_path = ROOT / pkg / "package-lock.json"
    if not lock_path.exists():
        pytest.skip(f"{pkg}/package-lock.json absent")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert lock["name"] == "auto-trade"
    assert lock["packages"][""]["name"] == "auto-trade"


# ================================================================= (7) brand SVGs are inert
def _svgs() -> list[Path]:
    return sorted((ROOT / "docs" / "brand").rglob("*.svg"))


def test_brand_svgs_exist():
    assert _svgs(), "no SVGs under docs/brand"


@pytest.mark.parametrize("svg", _svgs(), ids=lambda p: p.name)
def test_brand_svg_is_inert_xml(svg):
    text = svg.read_text(encoding="utf-8")
    root = ET.fromstring(text)  # raises on malformed XML
    assert root.tag.endswith("svg")
    low = text.lower()
    assert "<script" not in low
    assert not re.search(r"\bon[a-z]+\s*=", low), "event handler attribute"
    assert "<foreignobject" not in low
    assert not re.search(r"(?:xlink:)?href\s*=\s*[\"']\s*(?:https?:|//|javascript:|data:)", low)
    assert not re.search(r"url\(\s*[\"']?\s*(?:https?:|//)", low)
    assert not re.search(r"@import", low)
    for el in root.iter():
        for k, v in el.attrib.items():
            if k.endswith("href"):
                assert v.startswith("#"), f"{k}={v}"


# ================================================================= (8) outbound User-Agent
def test_ctb_user_agent_is_auto_trade():
    uas = []
    for py in sorted((ROOT / "ctb").rglob("*.py")):
        for m in re.finditer(r"[\"']User-Agent[\"']\s*:\s*[\"']([^\"']*)[\"']", py.read_text(encoding="utf-8"), re.I):
            uas.append((py.relative_to(ROOT).as_posix(), m.group(1)))
    assert uas, "no User-Agent header found under ctb/"
    for rel, ua in uas:
        assert re.search(r"(?<![\w-])auto-trade/\S+", ua), (rel, ua)
        assert not OLD_RE.search(ua), (rel, ua)
