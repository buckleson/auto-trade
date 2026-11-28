"""F-04: requirements.txt pins the full transitive closure with exact `==` versions, default index only."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REQ = ROOT / "requirements.txt"
# exact `==` pin, optionally followed by ONLY the marker `; sys_platform == "win32"`
MARKER = r'\s*;\s*sys_platform == "win32"'
PIN = re.compile(r"^[A-Za-z0-9_.-]+==[0-9][^\s;]*(?:" + MARKER + r")?$")
LOOSE = re.compile(r">=|~=|<|\*")  # the plan's acceptance grep: rg -n '>=|~=|<|\*' requirements.txt


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503


def strip_marker(line: str) -> str:
    """Drop the allowed win32 marker (the line must already have matched PIN)."""
    return re.sub(MARKER + "$", "", line)


def problems(text: str) -> list[str]:
    """Return a list of problems; empty means the file is an exact, index-only pin list."""
    out: list[str] = []
    seen: dict[str, int] = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if LOOSE.search(line):
            out.append(f"{n}: loose specifier: {line}")
        if line.startswith("-"):
            out.append(f"{n}: option line not allowed: {line}")  # -r, -c, -e, --index-url, --extra-index-url, ...
            continue
        if re.search(r"git\+|https?://|file:|\s@\s|^\S+@", line):
            out.append(f"{n}: URL/VCS dependency: {line}")
            continue
        if not PIN.match(line):
            out.append(f"{n}: not an exact pin: {line}")
            continue
        key = norm(line.split("==", 1)[0])  # name precedes the first `==`, marker or not
        if key in seen:
            out.append(f"{n}: duplicate of line {seen[key]}: {line}")
        seen[key] = n
    return out


def pins(text: str) -> dict[str, str]:
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and PIN.match(line):
            name, ver = strip_marker(line).split("==", 1)
            out[norm(name)] = ver
    return out


# ---------------------------------------------------------------- the validator itself
@pytest.mark.parametrize("text", [
    "",
    "\n\n",
    "# only a comment\n",
    "aiohttp==3.14.5\n\n# trailing comment\npytest==9.2.0\n",
    "  aiohttp==3.14.5  \n",
    "typing_extensions==4.16.0\nPygments==2.21.0\n",
    'colorama==0.4.6 ; sys_platform == "win32"',
    'colorama==0.4.6; sys_platform == "win32"',
    'colorama==0.4.6;sys_platform == "win32"',
    'colorama==0.4.6   ;   sys_platform == "win32"  ',
    'aiohttp==3.14.5\ncolorama==0.4.6 ; sys_platform == "win32"\npytest==9.2.0\n',
])
def test_validator_accepts_good_files(text):
    assert problems(text) == []


@pytest.mark.parametrize("text", [
    "-r other.txt",
    "-c constraints.txt",
    "-e .",
    "--index-url https://example.test/simple",
    "--extra-index-url https://example.test/simple",
    "-i https://example.test/simple",
    "--find-links /tmp",
    "git+https://github.com/aio-libs/aiohttp@v3",
    "aiohttp @ git+https://github.com/aio-libs/aiohttp",
    "aiohttp @ https://example.test/aiohttp.whl",
    "http://example.test/pkg.whl",
    "aiohttp @ file:///tmp/aiohttp.whl",
    "aiohttp>=3.10",
    "aiohttp~=3.10",
    "aiohttp<4",
    "aiohttp==3.*",
    "aiohttp",
    "aiohttp==3.14.5  # inline comment",
    "aiohttp==3.14.5 \\",
    "aiohttp===3.14.5",
    "aiohttp==v3",
    "aiohttp[speedups]==3.14.5",
    "aiohttp==3.14.5; python_version<'3.13'",
    "aiohttp==3.14.5 --hash=sha256:abc",
    "aiohttp==3.14.5\nAIOHTTP==3.14.5",
    "typing_extensions==4.16.0\ntyping-extensions==4.16.0",
    "zope.interface==1.0\nzope_interface==1.0",
    'colorama>=0.4.6 ; sys_platform == "win32"',
    'colorama~=0.4.6 ; sys_platform == "win32"',
    'colorama==0.4.* ; sys_platform == "win32"',
    'colorama ; sys_platform == "win32"',
    'colorama==0.4.6 ; python_version < "3.9"',
    'colorama==0.4.6 ; sys_platform == "linux"',
    'colorama==0.4.6 ; sys_platform != "win32"',
    "colorama==0.4.6 ; sys_platform == 'win32'",
    'colorama==0.4.6 ; sys_platform == "win32" and python_version < "3.9"',
    'colorama==0.4.6 ; sys_platform == "win32" or os_name == "nt"',
    'colorama==0.4.6 ; sys_platform == "win32" # c',
    'colorama==0.4.6 ; sys_platform=="win32"',
    'colorama==0.4.6 sys_platform == "win32"',
    'colorama==0.4.6 ; ',
    'colorama==0.4.6 ; sys_platform == "win32" --hash=sha256:abc',
    '-r other.txt ; sys_platform == "win32"',
    'git+https://x.test/c.git ; sys_platform == "win32"',
    'colorama @ https://x.test/c.whl ; sys_platform == "win32"',
    'colorama==0.4.6 ; sys_platform == "win32"\nColorama==0.4.6 ; sys_platform == "win32"',
    'colorama==0.4.6 ; sys_platform == "win32"\ncolorama==0.4.6',
])
def test_validator_rejects_bad_lines(text):
    assert problems(text) != []


# ---------------------------------------------------------------- the real file
def test_requirements_has_no_problems():
    text = REQ.read_text(encoding="utf-8")
    assert problems(text) == []


def test_plan_acceptance_greps():
    text = REQ.read_text(encoding="utf-8")
    assert not LOOSE.search(text)
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            assert PIN.match(line), line
            assert not line.startswith("-"), line


def test_direct_deps_present():
    p = pins(REQ.read_text(encoding="utf-8"))
    assert "aiohttp" in p and "pytest" in p


def test_header_documents_source_and_deferred_hashes():
    head = [ln for ln in REQ.read_text(encoding="utf-8").splitlines() if ln.startswith("#")]
    text = "\n".join(head).lower()
    assert "pip freeze" in text
    assert "hash" in text


def test_pinned_closure_matches_installed_environment():
    """Every package aiohttp/pytest need on this interpreter is pinned, at the installed version.

    Only meaningful in a venv built from requirements.txt; skipped elsewhere."""
    from importlib import metadata

    try:
        from packaging.requirements import Requirement
    except ImportError:
        pytest.skip("packaging not importable")
    p = pins(REQ.read_text(encoding="utf-8"))
    try:
        if metadata.version("aiohttp") != p["aiohttp"] or metadata.version("pytest") != p["pytest"]:
            pytest.skip("not running in a venv built from requirements.txt")
    except metadata.PackageNotFoundError:
        pytest.skip("aiohttp/pytest metadata not found")

    closure: dict[str, str] = {}
    stack = ["aiohttp", "pytest"]
    while stack:
        name = stack.pop()
        key = norm(name)
        if key in closure:
            continue
        dist = metadata.distribution(name)
        closure[key] = dist.version
        for r in dist.requires or []:
            req = Requirement(r)
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            stack.append(req.name)
    missing = sorted(set(closure) - set(p))
    assert missing == [], f"transitive deps not pinned: {missing}"
    wrong = {k: (p[k], v) for k, v in closure.items() if p[k] != v}
    assert wrong == {}, f"pinned != installed: {wrong}"
