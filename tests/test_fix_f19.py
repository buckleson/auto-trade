"""F-19: strict bool parsing / fail-closed validation on POST /api/settings, and safe query-param parsing
(`_int_q`, `_int_s`, `_hours_q`) on /api/decisions, /api/decision/{id}, /api/trades, /api/metrics,
/api/validation and /api/report.

Offline only: the real ctb.server.make_app on an aiohttp test server bound to 127.0.0.1 (start-up hooks removed,
so no feeds), a tmp SQLite DB, and `save_env` routed to a tmp .env. The real .env and ~ are never touched.

Plan source: docs/auto-trade/FIXES.md "F-19". Deviations from the plan that the merged code shows are listed in
docs/auto-trade/TESTRUN.md ("F-19" section).
"""

from __future__ import annotations

import asyncio
import json
import os

import pytest

BOOL_KEYS = {"allow_short": "CTB_ALLOW_SHORT", "exploration_mode": "CTB_EXPLORATION"}
N_DECISIONS = 1005
INT64_OVERFLOW = str(2 ** 63)  # one past SQLite's INTEGER range


# ---------------------------------------------------------------- helpers
def _engine(tmp_path, seed: int = 0):
    from ctb.config import Settings
    from ctb.engine import Engine

    s = Settings()
    s.db_path = tmp_path / "t.db"
    s.trading_enabled = False
    s.allow_short = True
    s.exploration_mode = False
    s.min_edge_r = 0.15
    s.min_setup_quality = 1.5
    s.risk_per_trade_pct = 0.5
    s.max_positions = 3
    s.explore_min_lean_r = 0.05
    s.explore_risk_pct = 0.1
    e = Engine(s)
    if seed:
        with e.db.lock:
            e.db.conn.executemany("INSERT INTO decisions (ts, symbol, action) VALUES (?, ?, ?)",
                                  [(1_700_000_000.0 + i, "BTCUSDT" if i % 2 else "ETHUSDT", "flat") for i in range(seed)])
            e.db.conn.commit()
    return e


def _run(engine, fn):
    from aiohttp.test_utils import TestClient, TestServer

    from ctb import server

    app = server.make_app(engine)
    app.on_startup.clear()  # engine.start() would open network feeds
    app.on_cleanup.clear()

    async def main():
        async with TestClient(TestServer(app, host="127.0.0.1")) as client:
            return await fn(client)
    try:
        return asyncio.run(main())
    finally:
        engine.db.conn.close()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Guards on defaults; save_env's os.environ.update is undone after each test."""
    for k in ("CTB_DEV_CORS", "CTB_HOST", "CTB_ALLOW_ANY_HOST"):
        monkeypatch.delenv(k, raising=False)
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """Route server.save_env to a tmp .env and record each call."""
    from ctb import server
    from ctb.config import save_env as real_save_env

    f = tmp_path / ".env"
    f.write_text("# test\nCTB_ALLOW_SHORT=1\nCTB_EXPLORATION=0\nCTB_MIN_EDGE_R=0.15\n", encoding="utf-8")
    calls: list[dict] = []

    def fake_save_env(updates, path=None):
        calls.append(dict(updates))
        real_save_env(updates, path=f)

    monkeypatch.setattr(server, "save_env", fake_save_env)
    return f, calls


def _snapshot(s) -> dict:
    return {k: getattr(s, k) for k in ("allow_short", "exploration_mode", "min_edge_r", "min_setup_quality",
                                       "risk_per_trade_pct", "max_positions", "explore_min_lean_r", "explore_risk_pct")}


def _post_settings(engine, body, raw: str | None = None):
    async def go(client):
        if raw is not None:
            r = await client.post("/api/settings", data=raw, headers={"Content-Type": "application/json"})
        else:
            r = await client.post("/api/settings", data=json.dumps(body), headers={"Content-Type": "application/json"})
        text = await r.text()
        return r.status, text
    return _run(engine, go)


def _assert_rejected(engine, env_file, before_state, before_bytes, status, text):
    f, calls = env_file
    assert status == 400, text
    assert "error" in json.loads(text)
    assert _snapshot(engine.s) == before_state
    assert calls == []
    assert f.read_bytes() == before_bytes


# ---------------------------------------------------------------- settings: bools accepted
FALSE_VALUES = ["false", "False", "FALSE", "False ", " false\t", "0", " 0 ", False]
TRUE_VALUES = ["true", "True", " TRUE ", "1", " 1", True]


@pytest.mark.parametrize("key", list(BOOL_KEYS))
@pytest.mark.parametrize("value", FALSE_VALUES)
def test_settings_bool_false_values_disable(tmp_path, env_file, key, value):
    f, calls = env_file
    engine = _engine(tmp_path)
    setattr(engine.s, key, True)
    status, text = _post_settings(engine, {key: value})
    assert status == 200, text
    assert getattr(engine.s, key) is False
    assert json.loads(text)[key] is False
    assert calls and calls[-1].get(BOOL_KEYS[key]) == "0"
    assert f"{BOOL_KEYS[key]}=0" in f.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("key", list(BOOL_KEYS))
@pytest.mark.parametrize("value", TRUE_VALUES)
def test_settings_bool_true_values_enable(tmp_path, env_file, key, value):
    f, calls = env_file
    engine = _engine(tmp_path)
    setattr(engine.s, key, False)
    status, text = _post_settings(engine, {key: value})
    assert status == 200, text
    assert getattr(engine.s, key) is True
    assert calls and calls[-1].get(BOOL_KEYS[key]) == "1"
    assert f"{BOOL_KEYS[key]}=1" in f.read_text(encoding="utf-8").splitlines()


def test_string_false_never_enables_either_flag(tmp_path, env_file):
    engine = _engine(tmp_path)
    engine.s.allow_short = False
    engine.s.exploration_mode = False
    status, text = _post_settings(engine, {"allow_short": "false", "exploration_mode": "false"})
    assert status == 200, text
    assert engine.s.allow_short is False and engine.s.exploration_mode is False


# ---------------------------------------------------------------- settings: bools rejected, fail closed
# JSON ints 0/1 are not accepted: the plan lists only JSON true/false and the strings "true/false/1/0".
BAD_BOOLS = ["yes", "no", "YES", "on", "off", "y", "n", "t", "f", "maybe", "nan", "", "   ", "truee", "1.0", "01", "-1",
             "２", "１", 0, 1, 2, -1, 0.0, 1.0, 0.5, None, [], {}, [True], {"v": True}, ["false"]]


@pytest.mark.parametrize("key", list(BOOL_KEYS))
@pytest.mark.parametrize("start", [True, False])
@pytest.mark.parametrize("value", BAD_BOOLS, ids=repr)
def test_settings_bad_bool_rejected_no_state_change(tmp_path, env_file, key, start, value):
    f, _ = env_file
    engine = _engine(tmp_path)
    setattr(engine.s, key, start)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, {key: value})
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)
    assert getattr(engine.s, key) is start


# ---------------------------------------------------------------- settings: body shape
@pytest.mark.parametrize("body", [[], [{"allow_short": False}], "allow_short", 1, 0, True, False, None, 1.5])
def test_settings_non_object_body_rejected(tmp_path, env_file, body):
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, body)
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


@pytest.mark.xfail(strict=True, reason="outside F-19 scope: req.json() JSONDecodeError is not caught (500)")
@pytest.mark.parametrize("raw", ["{", "not json", "{'allow_short': false}", ""])
def test_settings_malformed_json_is_400_not_500(tmp_path, env_file, raw):
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, None, raw=raw)
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


# ---------------------------------------------------------------- settings: mixed valid + invalid
@pytest.mark.parametrize("body", [
    {"min_edge_r": 0.5, "allow_short": "yes"},
    {"min_edge_r": 0.5, "exploration_mode": None},
    {"allow_short": False, "min_edge_r": "nan"},
    {"exploration_mode": True, "min_edge_r": 99},
    {"allow_short": False, "exploration_mode": True, "max_positions": 0},
    {"max_positions": 5, "allow_short": 2},
    {"max_positions": 5, "exploration_mode": True, "explore_risk_pct": -1},
    {"min_setup_quality": 2, "risk_per_trade_pct": 1, "allow_short": []},
    {"allow_short": "false", "exploration_mode": "true", "risk_per_trade_pct": "inf"},
], ids=lambda b: json.dumps(b))
def test_settings_mixed_valid_and_invalid_applies_nothing(tmp_path, env_file, body):
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, body)
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


# ---------------------------------------------------------------- settings: numeric keys
FLOAT_KEYS = ["min_edge_r", "min_setup_quality", "risk_per_trade_pct", "explore_min_lean_r", "explore_risk_pct"]
BAD_NUMBERS = [float("nan"), float("inf"), float("-inf"), "nan", "NaN", "inf", "-inf", "Infinity", "1e309", "-1e309",
               -1, -0.0001, 1e9, "abc", "", "  ", None, [], {}, [0.1]]


@pytest.mark.parametrize("key", FLOAT_KEYS)
@pytest.mark.parametrize("value", BAD_NUMBERS, ids=repr)
def test_settings_bad_float_rejected(tmp_path, env_file, key, value):
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, {key: value})
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


@pytest.mark.parametrize("key", FLOAT_KEYS)
def test_settings_huge_json_integer_is_400_not_500(tmp_path, env_file, key):
    """float(10**400) raises OverflowError, which parse_config does not catch."""
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, None, raw='{"%s": %s}' % (key, "9" * 400))
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


@pytest.mark.parametrize("value", [float("nan"), "nan", "inf", "1e309", "-1", -1, 0, 51, 10 ** 9, "9" * 400, "2.5", "1e3", "abc",
                                   "", "  ", None, [], {}], ids=repr)
def test_settings_bad_max_positions_rejected(tmp_path, env_file, value):
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, {"max_positions": value})
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


@pytest.mark.parametrize("value", [float("inf"), float("-inf")])
def test_settings_max_positions_infinity_is_400_not_500(tmp_path, env_file, value):
    """int(float('inf')) raises OverflowError, which the max_positions guard does not catch."""
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, {"max_positions": value})
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


@pytest.mark.xfail(strict=True, reason="outside F-19 scope: probe_rate is parsed after setattr/save_env with a bare float() (500)")
@pytest.mark.parametrize("value", ["abc", None, []])
def test_settings_bad_probe_rate_rejected_before_anything_applied(tmp_path, env_file, value):
    f, _ = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()
    status, text = _post_settings(engine, {"allow_short": False, "probe_rate": value})
    _assert_rejected(engine, env_file, before_state, before_bytes, status, text)


# ---------------------------------------------------------------- settings: regression (the UI payload)
def test_settings_normal_ui_payload_applies_typed_values(tmp_path, env_file):
    f, calls = env_file
    engine = _engine(tmp_path)
    body = {"min_edge_r": 0.2, "min_setup_quality": 2, "risk_per_trade_pct": 1, "allow_short": False, "max_positions": 4,
            "exploration_mode": True, "explore_min_lean_r": 0.1, "explore_risk_pct": 0.2}
    status, text = _post_settings(engine, body)
    assert status == 200, text
    s = engine.s
    assert s.min_edge_r == 0.2 and isinstance(s.min_edge_r, float)
    assert s.min_setup_quality == 2.0 and isinstance(s.min_setup_quality, float)
    assert s.risk_per_trade_pct == 1.0 and isinstance(s.risk_per_trade_pct, float)
    assert s.max_positions == 4 and type(s.max_positions) is int
    assert s.allow_short is False and s.exploration_mode is True
    assert s.explore_min_lean_r == 0.1 and s.explore_risk_pct == 0.2
    assert len(calls) == 1
    saved = calls[0]
    assert saved["CTB_ALLOW_SHORT"] == "0" and saved["CTB_EXPLORATION"] == "1"
    assert saved["CTB_MAX_POSITIONS"] == "4" and saved["CTB_MIN_EDGE_R"] == "0.2"
    lines = f.read_text(encoding="utf-8").splitlines()
    assert "CTB_ALLOW_SHORT=0" in lines and "CTB_EXPLORATION=1" in lines and "CTB_MIN_EDGE_R=0.2" in lines
    view = json.loads(text)
    assert view["allow_short"] is False and view["exploration_mode"] is True and view["max_positions"] == 4


def test_settings_unchanged_values_still_200(tmp_path, env_file):
    engine = _engine(tmp_path)
    status, text = _post_settings(engine, {"min_edge_r": 0.15, "allow_short": True, "max_positions": 3})
    assert status == 200, text
    assert engine.s.min_edge_r == 0.15 and engine.s.allow_short is True and engine.s.max_positions == 3


def test_settings_source_no_longer_coerces_with_typ():
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "ctb" / "server.py").read_text(encoding="utf-8")
    assert not re.search(r"typ\(body\[k\]\)", src)


# ---------------------------------------------------------------- /api/decisions limit
def _get(engine, path, params=None, headers=None):
    async def go(client):
        r = await client.get(path, params=params, headers=headers)
        text = await r.text()
        return r.status, text
    return _run(engine, go)


@pytest.mark.parametrize("limit,n", [
    (None, 100), ("", 100), ("-1", 1), ("0", 1), ("1", 1), ("5", 5), (" 7 ", 7), ("+3", 3), ("1000", 1000), ("1001", 1000),
    (str(10 ** 9), 1000), ("9" * 400, 1000), (INT64_OVERFLOW, 1000), ("-" + INT64_OVERFLOW, 1),
    ("-" + "9" * 400, 1),
])
def test_decisions_limit_clamped(tmp_path, limit, n):
    engine = _engine(tmp_path, seed=N_DECISIONS)
    status, text = _get(engine, "/api/decisions", None if limit is None else {"limit": limit})
    assert status == 200, text
    assert len(json.loads(text)) == n


@pytest.mark.parametrize("limit", ["abc", "1.5", "1e3", "nan", "inf", "-inf", "  ", "\t", "0x10", "1,000", "5abc",
                                   "../../etc", "1 OR 1=1", "1; DROP TABLE decisions", "²", "9" * 5000, "None", "[]"])
def test_decisions_bad_limit_is_400(tmp_path, limit):
    engine = _engine(tmp_path, seed=10)
    status, text = _get(engine, "/api/decisions", {"limit": limit})
    assert status == 400, text
    assert "error" in json.loads(text)
    assert engine_rows_intact(tmp_path, 10)


def engine_rows_intact(tmp_path, n) -> bool:
    import sqlite3

    c = sqlite3.connect(tmp_path / "t.db")
    try:
        return c.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == n
    finally:
        c.close()


@pytest.mark.parametrize("limit", ["١٢", "１２", "۱۲"])
def test_decisions_unicode_digit_limit_never_500(tmp_path, limit):
    """int() accepts non-ASCII decimal digits; either 400 or the clamped value is fine, never 500."""
    engine = _engine(tmp_path, seed=20)
    status, text = _get(engine, "/api/decisions", {"limit": limit})
    assert status in (200, 400), text
    if status == 200:
        assert len(json.loads(text)) == 12


@pytest.mark.parametrize("pairs,expect", [
    ([("limit", "5"), ("limit", "abc")], (200, 5)),
    ([("limit", "abc"), ("limit", "5")], (400, None)),
    ([("limit", "3"), ("limit", "2000")], (200, 3)),
])
def test_decisions_repeated_limit_uses_first(tmp_path, pairs, expect):
    """aiohttp's req.query.get returns the first value; later duplicates are ignored."""
    engine = _engine(tmp_path, seed=20)
    status, text = _get(engine, "/api/decisions", pairs)
    assert status == expect[0], text
    if expect[1] is not None:
        assert len(json.loads(text)) == expect[1]


@pytest.mark.parametrize("sym", ["' OR '1'='1", "BTCUSDT' --", "BTCUSDT'; DROP TABLE decisions; --", "%", "*",
                                 '" OR ""="', "BTCUSDT\" OR 1=1 --"])
def test_decisions_injection_shaped_symbol_is_bound(tmp_path, sym):
    engine = _engine(tmp_path, seed=10)
    status, text = _get(engine, "/api/decisions", {"symbol": sym})
    assert status == 200, text
    assert json.loads(text) == []
    assert engine_rows_intact(tmp_path, 10)


def test_decisions_real_symbol_filter_still_works(tmp_path):
    engine = _engine(tmp_path, seed=10)
    status, text = _get(engine, "/api/decisions", {"symbol": "BTCUSDT", "limit": "100"})
    assert status == 200
    rows = json.loads(text)
    assert len(rows) == 5 and {r["symbol"] for r in rows} == {"BTCUSDT"}


# ---------------------------------------------------------------- /api/decision/{id}
@pytest.mark.parametrize("did", ["abc", "1.5", "1e3", "nan", "0x1", "1%20OR%201=1", "1;DROP", "%27", "-", "²"])
def test_decision_non_numeric_id_is_400(tmp_path, did):
    engine = _engine(tmp_path, seed=3)
    status, text = _get(engine, f"/api/decision/{did}")
    assert status == 400, text
    assert "error" in json.loads(text)
    assert engine_rows_intact(tmp_path, 3)


@pytest.mark.parametrize("did", ["-1", "0", "999999", "-999999"])
def test_decision_missing_or_negative_id_is_404(tmp_path, did):
    engine = _engine(tmp_path, seed=3)
    status, text = _get(engine, f"/api/decision/{did}")
    assert status == 404, text


@pytest.mark.parametrize("did", [INT64_OVERFLOW, "9" * 30, "-" + INT64_OVERFLOW])
def test_decision_out_of_int64_id_is_not_500(tmp_path, did):
    """SQLite cannot bind ints outside int64 (OverflowError); expect 400 or 404, never 500."""
    engine = _engine(tmp_path, seed=3)
    status, text = _get(engine, f"/api/decision/{did}")
    assert status in (400, 404), text


def test_decision_existing_id_is_200(tmp_path):
    engine = _engine(tmp_path, seed=3)
    status, text = _get(engine, "/api/decision/2")
    assert status == 200, text
    assert json.loads(text)["id"] == 2


# ---------------------------------------------------------------- run / hours
RUN_ENDPOINTS = ["/api/trades", "/api/metrics", "/api/validation", "/api/report"]
BAD_RUNS = ["abc", "../../etc", "1e3", "1.5", "nan", "inf", "  ", "1 OR 1=1", "1; DROP TABLE trades; --", "' OR '1'='1",
            "0x1", "9" * 5000]


@pytest.mark.parametrize("path", RUN_ENDPOINTS)
@pytest.mark.parametrize("run", BAD_RUNS)
def test_bad_run_is_400(tmp_path, path, run):
    engine = _engine(tmp_path)
    status, text = _get(engine, path, {"run": run})
    assert status == 400, text
    assert "error" in json.loads(text)


@pytest.mark.parametrize("path", RUN_ENDPOINTS)
@pytest.mark.parametrize("run", [None, "", "1", "-1", "0", "42", str(2 ** 62)])
def test_ok_run_is_200(tmp_path, path, run):
    """-1 and 0 clamp to run 1 (lo=1); an unknown run gives an empty result, not an error."""
    engine = _engine(tmp_path)
    status, text = _get(engine, path, None if run is None else {"run": run})
    assert status == 200, text
    if path == "/api/trades":
        assert json.loads(text) == []


@pytest.mark.parametrize("path", RUN_ENDPOINTS)
def test_run_outside_int64_is_not_500(tmp_path, path):
    """`run` has no upper clamp; SQLite cannot bind 2**63 (OverflowError). Plan: no 500 for any query value."""
    engine = _engine(tmp_path)
    status, text = _get(engine, path, {"run": INT64_OVERFLOW})
    assert status in (200, 400), text


@pytest.mark.parametrize("path", RUN_ENDPOINTS)
def test_run_int64_overflow_is_400(tmp_path, path):
    """R2-c: `run` is unbounded and bound into SQLite, so 2**63 is exactly a 400 (tightens the test above)."""
    engine = _engine(tmp_path)
    status, text = _get(engine, path, {"run": INT64_OVERFLOW})
    assert status == 400, text
    assert "error" in json.loads(text)


@pytest.mark.parametrize("path", RUN_ENDPOINTS)
def test_repeated_run_uses_first(tmp_path, path):
    engine = _engine(tmp_path)
    status, _ = _get(engine, path, [("run", "abc"), ("run", "1")])
    assert status == 400


def test_validation_filters_echo_the_parsed_run(tmp_path):
    engine = _engine(tmp_path)
    status, text = _get(engine, "/api/validation", {"run": "-7"})
    assert status == 200, text
    assert json.loads(text)["filters"]["run"] == 1


@pytest.mark.parametrize("hours", ["abc", "nan", "NaN", "inf", "-inf", "Infinity", "1e309", "-5", "-0.0001", "0", "0.0",
                                   "-0", "  ", "1 OR 1=1", "../../etc", "1,5", "0x10"])
def test_metrics_bad_hours_is_400(tmp_path, hours):
    engine = _engine(tmp_path)
    status, text = _get(engine, "/api/metrics", {"hours": hours})
    assert status == 400, text
    assert "error" in json.loads(text)


@pytest.mark.parametrize("hours", [None, "", "1", "0.5", " 2 ", "24", "1e9", "1e300", str(10 ** 30)])
def test_metrics_ok_hours_is_200(tmp_path, hours):
    engine = _engine(tmp_path)
    status, text = _get(engine, "/api/metrics", None if hours is None else {"hours": hours})
    assert status == 200, text


@pytest.mark.parametrize("params", [
    {"symbol": "' OR '1'='1"}, {"symbol": "BTCUSDT'; DROP TABLE decisions; --"}, {"tf": "1m' OR 1=1 --"},
    {"qset": "%' OR 1=1 --"}, {"qset": "%"}, {"model": "kairos' OR '1'='1"}, {"model": "x\"; DROP TABLE runs; --"},
])
def test_metrics_injection_shaped_strings_are_bound(tmp_path, params):
    engine = _engine(tmp_path, seed=10)
    status, text = _get(engine, "/api/metrics", params)
    assert status == 200, text
    assert engine_rows_intact(tmp_path, 10)


@pytest.mark.parametrize("path", ["/api/validation", "/api/report"])
@pytest.mark.parametrize("params", [{"model": "kairos' OR '1'='1"}, {"tf": "1m'; DROP TABLE decisions; --"}])
def test_validation_report_injection_shaped_strings_are_bound(tmp_path, path, params):
    """/api/report does not read `tf`, so the `tf` case only proves that endpoint does not fail; binding of `tf`
    is covered by the /api/metrics and /api/validation cases."""
    engine = _engine(tmp_path, seed=10)
    status, text = _get(engine, path, params)
    assert status == 200, text
    assert engine_rows_intact(tmp_path, 10)


@pytest.mark.parametrize("path", ["/api/metrics", "/api/report"])
def test_metrics_and_report_with_unscored_decisions_are_200(tmp_path, path):
    """R2-c: ok decisions whose request_bytes is NULL must not 500 (empty-subset mean)."""
    engine = _engine(tmp_path, seed=10)
    status, text = _get(engine, path)
    assert status == 200, text


def test_metrics_closed_trades_with_null_ev_r_are_200(tmp_path):
    engine = _engine(tmp_path, seed=10)
    with engine.db.lock:
        engine.db.conn.execute(
            "INSERT INTO trades (symbol, side, status, realized_pnl, risk_usd, closed_ts, ev_r) "
            "VALUES ('BTCUSDT', 'long', 'closed', 1.0, 1.0, 1700000000.0, NULL)")
        engine.db.conn.commit()
    status, text = _get(engine, "/api/metrics")
    assert status == 200, text
    body = json.loads(text)
    assert body["trading"]["closed"] == 1
    assert body["trading"]["avg_predicted_ev_r"] is None


# ---------------------------------------------------------------- Host / Origin guards still run first
@pytest.mark.parametrize("path,params", [
    ("/api/decisions", {"limit": "abc"}), ("/api/decision/abc", None), ("/api/trades", {"run": "abc"}),
    ("/api/metrics", {"hours": "nan"}), ("/api/validation", {"run": "x"}), ("/api/report", {"run": "x"}),
])
def test_bad_host_gets_421_before_param_parsing(tmp_path, path, params):
    engine = _engine(tmp_path)
    status, text = _get(engine, path, params, headers={"Host": "evil.example"})
    assert status == 421, text


@pytest.mark.parametrize("body", [{"allow_short": "yes"}, {"allow_short": False}, []])
def test_settings_bad_host_gets_421_and_nothing_applied(tmp_path, env_file, body):
    f, calls = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()

    async def go(client):
        r = await client.post("/api/settings", json=body, headers={"Host": "evil.example"})
        return r.status

    assert _run(engine, go) == 421
    assert _snapshot(engine.s) == before_state and calls == [] and f.read_bytes() == before_bytes


@pytest.mark.parametrize("body", [{"allow_short": "yes"}, {"allow_short": False, "exploration_mode": True}, []])
def test_settings_cross_origin_gets_403_and_nothing_applied(tmp_path, env_file, body):
    f, calls = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()

    async def go(client):
        r = await client.post("/api/settings", json=body, headers={"Origin": "https://evil.example"})
        return r.status

    assert _run(engine, go) == 403
    assert _snapshot(engine.s) == before_state and calls == [] and f.read_bytes() == before_bytes


def test_settings_non_json_content_type_gets_415_and_nothing_applied(tmp_path, env_file):
    f, calls = env_file
    engine = _engine(tmp_path)
    before_state, before_bytes = _snapshot(engine.s), f.read_bytes()

    async def go(client):
        r = await client.post("/api/settings", data='{"allow_short": false}', headers={"Content-Type": "text/plain"})
        return r.status

    assert _run(engine, go) == 415
    assert _snapshot(engine.s) == before_state and calls == [] and f.read_bytes() == before_bytes
