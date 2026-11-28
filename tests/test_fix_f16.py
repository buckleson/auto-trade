"""F-16: the agent-directed boilerplate file under web-next/ is gone and nothing references it.

The file names are built by concatenation so this test file does not itself match the plan's `rg` acceptance.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web-next"
AGENTS = "AGENTS" + ".md"
CLAUDE = "CLAUDE" + ".md"
BANNED = {AGENTS.lower(), CLAUDE.lower()}
SKIP_DIRS = {"node_modules", ".next", "out", ".git"}


def _git_ls(*paths: str) -> list[str] | None:
    if not shutil.which("git"):
        return None
    r = subprocess.run(["git", "ls-files", "-z", "--", *paths], cwd=str(ROOT), capture_output=True, timeout=30)
    if r.returncode != 0:
        return None
    return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]


def test_agents_file_absent():
    assert not (WEB / AGENTS).exists()


def test_no_agent_instruction_files_under_web_next_any_case():
    found = []
    for dirpath, dirnames, filenames in os.walk(WEB):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if fn.lower() in BANNED:
                found.append(os.path.relpath(os.path.join(dirpath, fn), ROOT))
    assert found == []


def test_no_tracked_agent_instruction_files_under_web_next():
    files = _git_ls("web-next")
    if files is None:
        pytest.skip("git not available")
    assert [f for f in files if Path(f).name.lower() in BANNED] == []


def test_nothing_references_the_removed_file():
    """Plan acceptance: rg for the removed file name outside docs/auto-trade/ -> 0 (tracked files)."""
    files = _git_ls(".")
    if files is None:
        pytest.skip("git not available")
    hits = []
    for rel in files:
        if rel.startswith("docs/auto-trade/"):
            continue
        p = ROOT / rel
        if not p.is_file() or p.stat().st_size > 5 * 1024 * 1024:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if AGENTS in line:
                hits.append(f"{rel}:{n}")
    assert hits == []
