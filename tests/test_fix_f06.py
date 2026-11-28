"""F-06: `.env.example` CTB_SYMBOLS equals the code default (ctb/config.py Settings.symbols)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / ".env.example"
CONFIG = ROOT / "ctb" / "config.py"
SYM_RE = re.compile(r"^[A-Z0-9]+USDT$")


def _active_lines(name: str) -> list[str]:
    out = []
    for ln in EXAMPLE.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s and not s.startswith("#") and s.partition("=")[0].strip() == name:
            out.append(s)
    return out


def _example_symbols_raw() -> str:
    lines = _active_lines("CTB_SYMBOLS")
    assert len(lines) == 1, f"expected exactly one active CTB_SYMBOLS line, got {lines}"
    return lines[0].partition("=")[2]


def _code_default_from_source() -> str:
    m = re.search(r'_list\(\s*"CTB_SYMBOLS"\s*,\s*"([^"]*)"\s*\)', CONFIG.read_text(encoding="utf-8"))
    assert m, "CTB_SYMBOLS default not found in ctb/config.py"
    return m.group(1)


def test_example_equals_code_default_runtime(monkeypatch):
    from ctb import config

    monkeypatch.delenv("CTB_SYMBOLS", raising=False)
    default = config.Settings().symbols
    monkeypatch.setenv("CTB_SYMBOLS", _example_symbols_raw())
    from_example = config.Settings().symbols
    assert from_example == default


def test_example_equals_code_default_textually():
    assert _example_symbols_raw() == _code_default_from_source()


def test_expected_default_list():
    assert _example_symbols_raw().split(",") == ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT"]


@pytest.mark.parametrize("sym", ["HYPEUSDT", "SOXLUSDT", "XAUUSDT"])
def test_removed_symbols_absent_everywhere_in_example(sym):
    assert sym not in EXAMPLE.read_text(encoding="utf-8")


def test_every_symbol_well_formed_and_unique():
    raw = _example_symbols_raw()
    assert raw == raw.strip() and " " not in raw and not raw.endswith(",") and ",," not in raw
    syms = raw.split(",")
    assert syms, "empty symbol list"
    for s in syms:
        assert SYM_RE.match(s), s
    assert len(set(syms)) == len(syms), "duplicate symbols"


def test_code_default_symbols_well_formed():
    for s in _code_default_from_source().split(","):
        assert SYM_RE.match(s), s


def test_comment_updated():
    text = EXAMPLE.read_text(encoding="utf-8")
    assert "Run 3 setup" not in text
    lines = text.splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.strip().startswith("CTB_SYMBOLS="))
    assert "same as the built-in default" in lines[i - 1]


def test_load_dotenv_of_example_yields_default(tmp_path, monkeypatch):
    """Copying .env.example to .env must not change the symbol universe (config.load_dotenv path)."""
    from ctb import config

    copy = tmp_path / ".env"
    copy.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.delenv("CTB_SYMBOLS", raising=False)
    default = config.Settings().symbols
    # load only CTB_SYMBOLS from the copy into a monkeypatched env (other keys must not leak into this process)
    monkeypatch.setattr(config.os, "environ", dict(config.os.environ))
    config.load_dotenv(copy)
    value = config.os.environ.get("CTB_SYMBOLS")
    monkeypatch.undo()
    assert value is not None
    assert [s.strip().upper() for s in value.split(",") if s.strip()] == default
