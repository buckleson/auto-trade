"""F-18: README discloses what the model vendor receives; the change adds no URL hosts outside the audit baseline.

Plan note: FIXES.md words the negative as "receives no keys, balances or account ids"; the README says
"API keys, account balances and account ids are not sent", and also discloses Kairos news text. The checks below
accept either phrasing and only require the plan's facts.
"""

from __future__ import annotations

import fnmatch
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
BASE = "34be114"
# docs/auto-trade/AUDIT_PLAN.md "Expected outbound hosts (allowlist baseline)"
BASELINE = ["api.bybit.com", "api-demo.bybit.com", "api-testnet.bybit.com", "stream*.bybit.com", "minara.cloud",
            "api.typesafe.ai", "api.alternative.me", "query1.finance.yahoo.com", "www.coindesk.com", "cointelegraph.com",
            "decrypt.co", "api.coingecko.com", "api.github.com", "fonts.googleapis.com", "fonts.gstatic.com",
            "registry.npmjs.org"]
# The project's own hosts after the white-label: README now legitimately links the owner's site and GitHub org.
BASELINE += ["buckleson.github.io", "github.com"]
# any-LLM provider hosts (ctb/models.py LLM_PROVIDERS)
BASELINE += ["api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com", "api.mistral.ai"]
URL_HOST = re.compile(r"\b(?:https?|wss?)://([^/\s)\]>\"'`<]+)", re.I)


def hosts(text: str) -> set[str]:
    out = set()
    for h in URL_HOST.findall(text):
        h = h.rsplit("@", 1)[-1].split(":", 1)[0].lower().rstrip(".")
        if h:
            out.add(h)
    return out


def in_baseline(h: str) -> bool:
    return any(fnmatch.fnmatchcase(h, pat) for pat in BASELINE)


def _git(*args: str) -> str | None:
    if not shutil.which("git"):
        return None
    r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    return r.stdout if r.returncode == 0 else None


@pytest.fixture(scope="module")
def readme() -> str:
    return README.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def para(readme) -> str:
    lines = readme.splitlines()
    idx = [i for i, ln in enumerate(lines) if re.search(r"\*\*Privacy\.?\*\*", ln)]
    assert len(idx) == 1, "expected exactly one **Privacy.** paragraph"
    out = [lines[idx[0]]]
    for ln in lines[idx[0] + 1:]:
        if not ln.strip() or re.match(r"\s*[-*] ", ln) or ln.startswith("#"):
            break
        out.append(ln)
    return " ".join(s.strip() for s in out)


def test_privacy_paragraph_near_model_key_section(readme):
    lines = readme.splitlines()
    p = next(i for i, ln in enumerate(lines) if "**Privacy" in ln)
    k = [i for i, ln in enumerate(lines) if "CTB_MODEL_PROVIDER" in ln or "KAIROS_API_KEY" in ln]
    assert k and min(abs(p - i) for i in k) <= 15


def test_names_both_model_hosts(para):
    assert "minara.cloud" in para and "api.typesafe.ai" in para


def test_states_what_is_sent(para):
    low = para.lower()
    assert "market state" in low
    assert re.search(r"up to 3\b[^.]*headlines", low)
    for word in ("side", "entry", "unrealized pnl", "minutes open"):
        assert word in low, word
    assert "every decision" in low


def test_states_what_is_not_sent(para):
    sentences = re.split(r"(?<=[.!?])\s+", para)
    neg = [s.lower() for s in sentences if "balance" in s.lower()]
    assert neg, "no sentence about balances"
    s = neg[0]
    assert "key" in s and "account id" in s
    assert re.search(r"\b(not|no|never)\b", s)


def test_paragraph_adds_no_urls_outside_the_two_model_hosts(para):
    assert hosts(para) <= {"minara.cloud", "api.typesafe.ai"}


def test_readme_hosts_added_since_base_are_in_baseline(readme):
    before = _git("show", f"{BASE}:README.md")
    if before is None:
        pytest.skip(f"git or commit {BASE} not available")
    new = hosts(readme) - hosts(before)
    assert {h for h in new if not in_baseline(h)} == set()


def test_diff_added_lines_have_no_new_hosts():
    """F-18 touches README.md only. (safe-url.ts's JSDoc lists evil.com etc. as test inputs, so it is out of scope.)"""
    diff = _git("diff", "--unified=0", BASE, "--", "README.md")
    if diff is None:
        pytest.skip(f"git or commit {BASE} not available")
    added = "\n".join(ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    removed = "\n".join(ln[1:] for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    new = hosts(added) - hosts(removed)
    assert {h for h in new if not in_baseline(h)} == set(), sorted(new)


def test_host_helpers():
    assert hosts("see https://minara.cloud/x and http://user@Evil.COM:80/p") == {"minara.cloud", "evil.com"}
    assert in_baseline("stream-demo.bybit.com") and not in_baseline("evil.bybit.com.attacker")
    assert not in_baseline("www.bybit.com")


def test_new_foreign_host_is_still_rejected():
    assert not in_baseline("evil.example")
    assert not in_baseline("buckleson.github.io.evil.example")
    assert in_baseline("buckleson.github.io") and in_baseline("github.com")
    new = hosts("see https://evil.example/x and https://github.com/buckleson") - hosts("")
    assert {h for h in new if not in_baseline(h)} == {"evil.example"}
