"""F-15: web-next direct deps are exact-pinned to the versions package-lock.json already resolves (json stdlib only).

The git-based checks compare with the pre-batch-2 commit b0fb33d and skip if git or that commit is unavailable.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "web-next" / "package.json"
LOCK = ROOT / "web-next" / "package-lock.json"
BASE = "b0fb33d"
SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
EXACT = re.compile(r"^\d+\.\d+\.\d+$")  # no ranges, tags or prerelease/build suffixes
REGISTRY = "https://registry.npmjs.org/"


@pytest.fixture(scope="module")
def pkg() -> dict:
    return json.loads(PKG.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def lock() -> dict:
    return json.loads(LOCK.read_text(encoding="utf-8"))


def _specs(d: dict) -> list[tuple[str, str, str]]:
    return [(sec, name, spec) for sec in SECTIONS for name, spec in (d.get(sec) or {}).items()]


def _git_json(path: str) -> dict | None:
    if not shutil.which("git"):
        return None
    r = subprocess.run(["git", "show", f"{BASE}:{path}"], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    return json.loads(r.stdout) if r.returncode == 0 else None


def test_lock_parses_and_is_v3(lock, pkg):
    assert lock.get("lockfileVersion") == 3
    assert isinstance(lock.get("packages"), dict) and "" in lock["packages"]
    assert lock.get("name") == pkg.get("name") == lock["packages"][""].get("name")
    assert lock.get("version") == pkg.get("version") == lock["packages"][""].get("version")


def test_has_direct_deps(pkg):
    assert pkg.get("dependencies") and pkg.get("devDependencies")


def test_every_spec_is_exact_semver(pkg):
    bad = [(s, n, v) for s, n, v in _specs(pkg) if not EXACT.match(v)]
    assert bad == [], bad


def test_no_range_characters_in_package_json():
    # mirrors the acceptance grep: rg -n '"[\^~]' web-next/package.json -> 0
    assert not re.search(r'"[\^~]', PKG.read_text(encoding="utf-8"))


@pytest.mark.parametrize("prefix", ["git+", "git:", "github:", "file:", "link:", "http:", "https:", "npm:", "workspace:"])
def test_no_non_registry_specs(pkg, lock, prefix):
    for _, n, v in _specs(pkg) + _specs(lock["packages"][""]):
        assert not v.lower().startswith(prefix), f"{n}: {v}"
        assert "/" not in v, f"{n}: {v}"  # user/repo shorthand or path


def test_each_spec_equals_lock_resolved_version(pkg, lock):
    pk = lock["packages"]
    for sec, name, spec in _specs(pkg):
        entry = pk.get(f"node_modules/{name}")
        assert entry is not None, f"{name} not installed at top level in the lock"
        assert spec == entry.get("version"), f"{sec}/{name}: package.json {spec} != lock {entry.get('version')}"
        assert not entry.get("link"), f"{name} is a link in the lock"


def test_lock_root_specs_equal_package_json(pkg, lock):
    root = lock["packages"][""]
    for sec in SECTIONS:
        assert (root.get(sec) or {}) == (pkg.get(sec) or {}), sec


def test_direct_deps_resolve_from_npm_registry_with_integrity(pkg, lock):
    pk = lock["packages"]
    for _, name, spec in _specs(pkg):
        e = pk[f"node_modules/{name}"]
        assert e.get("resolved", "").startswith(REGISTRY), f"{name}: {e.get('resolved')}"
        assert e["resolved"].endswith(f"-{spec}.tgz"), f"{name}: {e['resolved']}"
        assert str(e.get("integrity", "")).startswith("sha512-"), name


def test_dependencies_and_dev_dependencies_disjoint(pkg):
    assert not set(pkg.get("dependencies", {})) & set(pkg.get("devDependencies", {}))


def test_no_install_scripts_or_overrides_added(pkg):
    scripts = pkg.get("scripts", {})
    for hook in ("preinstall", "install", "postinstall", "prepare"):
        assert hook not in scripts, hook
    assert "overrides" not in pkg and "resolutions" not in pkg


# ---------------------------------------------------------------- vs the pre-change commit
def test_same_dependency_names_as_base_and_within_old_ranges(pkg):
    base = _git_json("web-next/package.json")
    if base is None:
        pytest.skip(f"git or commit {BASE} not available")
    for sec in SECTIONS:
        assert set(base.get(sec) or {}) == set(pkg.get(sec) or {}), f"{sec}: dependency set changed"
    for sec, name, old in _specs(base):
        new = pkg[sec][name]
        if old.startswith("^"):
            want = old[1:].split(".")
            got = new.split(".")
            assert got[0] == want[0], f"{name}: {new} leaves major of {old}"
            if len(want) == 3:
                assert tuple(map(int, got)) >= tuple(map(int, want)), f"{name}: {new} below {old}"
        elif EXACT.match(old):
            assert new == old, f"{name}: exact pin changed {old} -> {new}"


def test_lock_changed_only_in_root_specs():
    base = _git_json("web-next/package-lock.json")
    if base is None:
        pytest.skip(f"git or commit {BASE} not available")
    cur = json.loads(LOCK.read_text(encoding="utf-8"))
    b_root, c_root = base["packages"].pop(""), cur["packages"].pop("")
    assert base == cur, "only packages[\"\"] may change (hand edit, no npm install)"
    for k in set(b_root) | set(c_root):
        if k not in SECTIONS:
            assert b_root.get(k) == c_root.get(k), k
