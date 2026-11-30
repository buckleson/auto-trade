"""T2 India market: ctb/market/india.py IndiaFeed, GET /api/in/quotes, GET /api/in/candles.

Offline only. HTTP is a scripted fake session (records every URL), or a real aiohttp client against an aiohttp
test server bound to 127.0.0.1 with YAHOO_CHART pointed at it. Spec: docs/auto-trade/TASKS-llm-india.md "T2".
"""

from __future__ import annotations

import asyncio
import json
import os
from urllib.parse import quote, unquote

import pytest
from yarl import URL

NOW = 1_764_500_000.0


# ---------------------------------------------------------------- fakes
def chart(price=100.0, prev=95.0, *, ts=None, o=None, h=None, lo=None, c=None, v=None, period=None, meta_extra=None,
          raw_meta=None) -> dict:
    ts = [1_764_000_000 + 60 * i for i in range(3)] if ts is None else ts
    n = len(ts)
    meta = {"regularMarketPrice": price, "previousClose": prev, "regularMarketTime": 1_764_400_000,
            "currentTradingPeriod": period or {"regular": {"start": NOW - 3600, "end": NOW + 3600}}}
    meta.update(meta_extra or {})
    return {"chart": {"result": [{
        "meta": raw_meta if raw_meta is not None else meta,
        "timestamp": ts,
        "indicators": {"quote": [{
            "open": [10.0 + i for i in range(n)] if o is None else o,
            "high": [12.0 + i for i in range(n)] if h is None else h,
            "low": [9.0 + i for i in range(n)] if lo is None else lo,
            "close": [11.0 + i for i in range(n)] if c is None else c,
            "volume": [1000 + i for i in range(n)] if v is None else v,
        }]},
    }], "error": None}}


class Content:
    def __init__(self, body: bytes):
        self.body = body

    async def read(self, n=-1):
        return self.body if n is None or n < 0 else self.body[:n]


class FakeResp:
    def __init__(self, status=200, body=b""):
        self.status = status
        self.content = Content(body if isinstance(body, bytes) else body.encode())

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    """route(ticker) -> FakeResp | Exception | dict (JSON-dumped). Records every call."""

    def __init__(self, route=None):
        self.route = route or (lambda t: chart())
        self.calls: list[dict] = []

    def get(self, url, *, headers=None, timeout=None, allow_redirects=True, **kw):
        self.calls.append({"url": str(url), "allow_redirects": allow_redirects, "timeout": timeout, "headers": headers})
        u = URL(str(url), encoded=True)
        ticker = unquote(u.raw_path.rsplit("/", 1)[-1])
        r = self.route(ticker)
        if isinstance(r, BaseException):
            raise r
        if isinstance(r, (dict, list)):
            r = FakeResp(200, json.dumps(r))
        return r


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("CTB_DEV_CORS", "CTB_HOST", "CTB_ALLOW_ANY_HOST"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def clock(monkeypatch):
    """Controllable time for ctb.market.india (cache TTL, market state)."""
    from ctb.market import india

    t = {"now": NOW}
    monkeypatch.setattr(india, "time", type("T", (), {"time": staticmethod(lambda: t["now"])}))
    return t


def _feed(route=None):
    from ctb.market.india import IndiaFeed

    s = FakeSession(route)
    return IndiaFeed(s), s


def strict_loads(text: str):
    def bad(c):
        raise ValueError(f"non-standard JSON constant {c}")
    return json.loads(text, parse_constant=bad)


# ---------------------------------------------------------------- fixed list / URL building
def test_fixed_list_shape():
    from ctb.market.india import SYMBOLS, TFS

    assert 25 <= len(SYMBOLS) <= 40
    assert SYMBOLS["NIFTY 50"][1] == "^NSEI" and SYMBOLS["SENSEX"][1] == "^BSESN"
    for sym, (name, ticker) in SYMBOLS.items():
        assert name and (ticker.endswith(".NS") or ticker.startswith("^"))
    assert set(TFS) == {"5", "15", "60", "D"}


def test_quotes_urls_only_fixed_tickers(clock):
    from ctb.market.india import SYMBOLS

    feed, s = _feed()
    out = asyncio.run(feed.quotes())
    assert len(out) == len(SYMBOLS)
    tickers = {t for _, t in SYMBOLS.values()}
    seen = set()
    for c in s.calls:
        u = URL(c["url"], encoded=True)
        assert u.scheme == "https" and u.host == "query1.finance.yahoo.com"
        assert u.raw_path.startswith("/v8/finance/chart/")
        seen.add(unquote(u.raw_path.rsplit("/", 1)[-1]))
        assert dict(u.query) == {"range": "1d", "interval": "1d"}
        assert c["allow_redirects"] is False
        assert c["timeout"] is not None and c["timeout"].total and c["timeout"].total <= 30
    assert seen == tickers
    # ^ is percent-encoded in the path
    assert any("%5ENSEI" in c["url"] for c in s.calls)


def test_quote_row_shape(clock):
    feed, _ = _feed()
    out = asyncio.run(feed.quotes())
    row = next(r for r in out if r["symbol"] == "RELIANCE")
    assert set(row) >= {"symbol", "name", "last", "prev_close", "change_pct", "ts"}
    assert row["name"] == "Reliance Industries" and row["last"] == 100.0 and row["prev_close"] == 95.0
    assert row["change_pct"] == round(100 * (100 / 95 - 1), 2) and row["ts"] == 1_764_400_000
    assert row["market_state"] == "open"


@pytest.mark.parametrize("tf,interval", [("5", "5m"), ("15", "15m"), ("60", "60m"), ("D", "1d")])
def test_candles_tf_maps(tf, interval, clock):
    feed, s = _feed()
    out = asyncio.run(feed.candles("TCS", tf))
    assert out["symbol"] == "TCS" and out["tf"] == tf and len(out["bars"]) == 3
    assert dict(URL(s.calls[0]["url"]).query)["interval"] == interval
    assert out["bars"][0] == {"time": 1_764_000_000, "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000.0}


@pytest.mark.parametrize("sym", ["../", "..%2f", "%2e%2e", "RELIANCE;x", "reliance", "Reliance", "RELIANCE.NS", "^NSEI",
                                 "ＲＥＬＩＡＮＣＥ", "RELIANCE\x00", " RELIANCE", "RELIANCE ", "nifty 50", "A" * 5000,
                                 "RELIANCE?range=max", "RELIANCE#x", "__class__", "", "TCS/../INFY"])
def test_feed_candles_unknown_symbol_no_request(sym, clock):
    feed, s = _feed()
    with pytest.raises(KeyError):
        asyncio.run(feed.candles(sym, "D"))
    assert s.calls == []


@pytest.mark.parametrize("tf", ["1", "d", "W", "60m", "", " D", "D ", "5.0", "05", "1d", "D\x00", "M"])
def test_feed_candles_bad_tf_no_request(tf, clock):
    feed, s = _feed()
    with pytest.raises(KeyError):
        asyncio.run(feed.candles("TCS", tf))
    assert s.calls == []


# ---------------------------------------------------------------- malformed Yahoo replies
def _err_chart():
    return {"chart": {"result": None, "error": {"code": "Not Found", "description": "No data found"}}}


MALFORMED = {
    "missing_meta": lambda: {"chart": {"result": [{"timestamp": [1], "indicators": {"quote": [{}]}}]}},
    "meta_not_dict": lambda: chart(raw_meta=[1, 2]),
    "empty_result": lambda: {"chart": {"result": []}},
    "null_result": lambda: {"chart": {"result": None}},
    "error_object": _err_chart,
    "no_chart": lambda: {"foo": 1},
    "list_body": lambda: [1, 2, 3],
    "not_json": lambda: FakeResp(200, b"<html>rate limited</html>"),
    "empty_body": lambda: FakeResp(200, b""),
    "result_not_dict": lambda: {"chart": {"result": ["x"]}},
    "http_500": lambda: FakeResp(500, b"{}"),
    "http_404": lambda: FakeResp(404, json.dumps(_err_chart()).encode()),
    "http_429": lambda: FakeResp(429, b""),
    "redirect": lambda: FakeResp(302, b""),
    "exception": lambda: OSError("boom"),
    "timeout": lambda: asyncio.TimeoutError(),
}


@pytest.mark.parametrize("kind", list(MALFORMED))
def test_one_bad_symbol_does_not_break_others(kind, clock):
    from ctb.market.india import SYMBOLS

    feed, s = _feed(lambda t: MALFORMED[kind]() if t == "INFY.NS" else chart())
    out = asyncio.run(feed.quotes())
    syms = {r["symbol"] for r in out}
    assert "INFY" not in syms and len(out) == len(SYMBOLS) - 1


@pytest.mark.parametrize("kind", list(MALFORMED))
def test_candles_malformed_raises(kind, clock):
    feed, _ = _feed(lambda t: MALFORMED[kind]())
    with pytest.raises(Exception):
        asyncio.run(feed.candles("INFY", "D"))


def test_quotes_all_fail_empty_list(clock):
    feed, _ = _feed(lambda t: OSError("down"))
    assert asyncio.run(feed.quotes()) == []


@pytest.mark.parametrize("meta,drop", [
    ({"regularMarketPrice": None}, True),
    ({"regularMarketPrice": "100"}, True),
    ({"regularMarketPrice": True}, True),
    ({"regularMarketPrice": float("nan")}, True),
    ({"regularMarketPrice": float("inf")}, True),
    ({"regularMarketPrice": 10 ** 400}, True),
    ({"previousClose": None, "chartPreviousClose": None}, False),
])
def test_quote_bad_numbers(meta, drop, clock):
    feed, _ = _feed(lambda t: chart(meta_extra=meta) if t == "TCS.NS" else chart())
    out = asyncio.run(feed.quotes())
    rows = {r["symbol"]: r for r in out}
    if drop:
        assert "TCS" not in rows
    else:
        assert rows["TCS"]["prev_close"] is None and rows["TCS"]["change_pct"] is None and rows["TCS"]["last"] == 100.0
    assert "RELIANCE" in rows


@pytest.mark.parametrize("prev,chart_prev,exp_prev", [(None, 90.0, 90.0), (0, 90.0, 90.0), (0, 0, 0.0),
                                                      (float("nan"), None, None), ("95", None, None)])
def test_prev_close_fallbacks(prev, chart_prev, exp_prev, clock):
    feed, _ = _feed(lambda t: chart(meta_extra={"previousClose": prev, "chartPreviousClose": chart_prev}))
    row = asyncio.run(feed.quotes())[0]
    assert row["prev_close"] == exp_prev
    assert (row["change_pct"] is None) == (not exp_prev)


def test_candles_skip_null_and_bad_bars(clock):
    ts = [1, 2, 3, 4, 5, 6]
    c = chart(ts=ts, o=[1.0, None, 1.0, 1.0, 1.0, 1.0], h=[2.0, 2.0, float("nan"), 2.0, 2.0, 2.0],
              lo=[0.5, 0.5, 0.5, "x", 0.5, 0.5], c=[1.5, 1.5, 1.5, 1.5, float("inf"), 1.5], v=[None, 1, 1, 1, 1, float("nan")])
    feed, _ = _feed(lambda t: c)
    out = asyncio.run(feed.candles("SBIN", "60"))
    assert [b["time"] for b in out["bars"]] == [1, 6]
    assert out["bars"][0]["volume"] == 0 and out["bars"][1]["volume"] == 0


def test_candles_closes_shorter_than_timestamps(clock):
    c = chart(ts=[1, 2, 3, 4], c=[1.0, 1.0])
    feed, _ = _feed(lambda t: c)
    out = asyncio.run(feed.candles("SBIN", "D"))
    assert [b["time"] for b in out["bars"]] == [1, 2]


def test_candles_volume_shorter_than_timestamps(clock):
    """Mismatched array lengths: a short `volume` array must only lose the volume, not the whole chart.
    india.py indexes `(q.get("volume") or ...)[i]` outside the per-bar try, so IndexError escapes."""
    c = chart(ts=[1, 2, 3, 4], v=[5, 6])
    feed, _ = _feed(lambda t: c)
    out = asyncio.run(feed.candles("SBIN", "D"))
    assert [b["time"] for b in out["bars"]] == [1, 2, 3, 4]


def test_candles_huge_int_bar_skipped(clock):
    """A single integer too large for float (json.loads keeps it an int) must drop that bar, not the chart:
    _num's float() raises OverflowError outside the (KeyError, IndexError, TypeError) guard."""
    c = chart(ts=[1, 2], c=[10 ** 400, 1.0])
    feed, _ = _feed(lambda t: c)
    out = asyncio.run(feed.candles("SBIN", "D"))
    assert [b["time"] for b in out["bars"]] == [2]


@pytest.mark.parametrize("bad_ts", [None, "1", 1.5])
def test_candles_non_int_timestamps_skipped(bad_ts, clock):
    c = chart(ts=[bad_ts, 2])
    feed, _ = _feed(lambda t: c)
    out = asyncio.run(feed.candles("SBIN", "D"))
    assert [b["time"] for b in out["bars"]] == [2]


@pytest.mark.parametrize("res", [
    {"meta": {}, "timestamp": None, "indicators": None},
    {"meta": {}},
    {"meta": {}, "timestamp": [1], "indicators": {"quote": []}},
    {"meta": {}, "timestamp": [1], "indicators": {"quote": [None]}},
    {"meta": {}, "timestamp": [1], "indicators": {"quote": [{"close": None}]}},
])
def test_candles_empty_shapes(res, clock):
    feed, _ = _feed(lambda t: {"chart": {"result": [res]}})
    out = asyncio.run(feed.candles("SBIN", "D"))
    assert out["bars"] == [] and out["market_state"] == "unknown"


# ---------------------------------------------------------------- market state
@pytest.mark.parametrize("period,state", [
    ({"regular": {"start": NOW - 7200, "end": NOW - 3600}}, "closed"),
    ({"regular": {"start": NOW + 3600, "end": NOW + 7200}}, "closed"),
    ({"regular": {"start": NOW - 1, "end": NOW + 1}}, "open"),
    ({"regular": {"start": None, "end": None}}, "unknown"),
    ({"regular": "x"}, "unknown"),
    ({}, "unknown"),
])
def test_market_state(period, state, clock):
    feed, _ = _feed(lambda t: chart(period=period if period else {"x": 1}))
    rows = asyncio.run(feed.quotes())
    assert rows and all(r["market_state"] == state for r in rows)  # closed market still returns last data
    assert asyncio.run(feed.candles("ITC", "D"))["market_state"] == state


# ---------------------------------------------------------------- body cap
def test_oversize_body_refused(clock):
    from ctb.market.india import MAX_BODY

    pad = " " * (MAX_BODY + 10)
    big = FakeResp(200, (json.dumps(chart()) + pad).encode())  # valid JSON, just too big
    feed, _ = _feed(lambda t: big)
    with pytest.raises(Exception):
        asyncio.run(feed.candles("ITC", "D"))


def test_body_just_under_cap_ok(clock):
    from ctb.market.india import MAX_BODY

    raw = json.dumps(chart())
    ok = FakeResp(200, (raw + " " * (MAX_BODY - len(raw))).encode())
    feed, _ = _feed(lambda t: ok)
    assert len(asyncio.run(feed.candles("ITC", "D"))["bars"]) == 3


# ---------------------------------------------------------------- cache
def test_cache_60s(clock):
    from ctb.market.india import SYMBOLS

    feed, s = _feed()
    asyncio.run(feed.quotes())
    n = len(s.calls)
    assert n == len(SYMBOLS)
    clock["now"] += 59
    asyncio.run(feed.quotes())
    asyncio.run(feed.candles("TCS", "D"))  # different (interval, range): its own cache entry
    assert len(s.calls) == n + 1
    asyncio.run(feed.candles("TCS", "D"))
    assert len(s.calls) == n + 1
    clock["now"] += 2
    asyncio.run(feed.quotes())
    assert len(s.calls) == 2 * n + 1


def test_last_good_fallback(clock):
    state = {"fail": False, "price": 100.0}

    def route(t):
        return OSError("down") if state["fail"] else chart(price=state["price"])

    feed, s = _feed(route)
    first = asyncio.run(feed.quotes())
    state.update(fail=True)
    clock["now"] += 3600
    stale = asyncio.run(feed.quotes())
    strip = lambda rows: [{k: v for k, v in r.items() if k != "market_state"} for r in rows]  # noqa: E731
    assert strip(stale) == strip(first) and len(stale) == len(first)
    assert all(r["market_state"] == "closed" for r in stale)  # recomputed from the cached trading period
    # recovers with fresh data once Yahoo answers again
    state.update(fail=False, price=200.0)
    clock["now"] += 61
    assert all(r["last"] == 200.0 for r in asyncio.run(feed.quotes()))


def test_candles_last_good_fallback(clock):
    state = {"fail": False}
    feed, s = _feed(lambda t: OSError("x") if state["fail"] else chart())
    good = asyncio.run(feed.candles("TCS", "5"))
    state["fail"] = True
    clock["now"] += 600
    assert asyncio.run(feed.candles("TCS", "5")) == good
    with pytest.raises(Exception):  # nothing cached for another tf
        asyncio.run(feed.candles("TCS", "15"))


def test_failure_not_cached(clock):
    state = {"fail": True}
    feed, s = _feed(lambda t: OSError("x") if state["fail"] else chart())
    with pytest.raises(Exception):
        asyncio.run(feed.candles("TCS", "D"))
    state["fail"] = False
    assert len(asyncio.run(feed.candles("TCS", "D"))["bars"]) == 3


# ---------------------------------------------------------------- real aiohttp against a local server
def _local_yahoo(monkeypatch, handler, fn):
    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    from ctb.market import india

    hits: list[str] = []

    async def h(req):
        hits.append(req.path_qs)
        return await handler(req)

    async def other(req):
        hits.append("OTHER " + req.path_qs)
        return web.json_response(chart())

    async def main():
        app = web.Application()
        app.router.add_get("/v8/finance/chart/{t}", h)
        app.router.add_get("/elsewhere", other)
        async with TestServer(app, host="127.0.0.1") as srv:
            monkeypatch.setattr(india, "YAHOO_CHART", f"http://127.0.0.1:{srv.port}/v8/finance/chart/")
            async with aiohttp.ClientSession() as sess:
                return await fn(india.IndiaFeed(sess))
    return asyncio.run(main()), hits


def test_real_redirect_refused(monkeypatch):
    from aiohttp import web

    async def handler(req):
        raise web.HTTPFound("/elsewhere")

    async def fn(feed):
        try:
            await feed.candles("TCS", "D")
        except Exception as e:  # noqa: BLE001
            return e
        return None

    err, hits = _local_yahoo(monkeypatch, handler, fn)
    assert err is not None and all(not h.startswith("OTHER") for h in hits) and len(hits) == 1


def test_real_chunked_body_read_fully(monkeypatch):
    """A normal-size reply that arrives in several chunks must parse. `r.content.read(n)` returns as soon as
    some bytes are buffered (up to n, not exactly n), so a multi-chunk body is truncated and json.loads fails."""
    from aiohttp import web

    body = json.dumps(chart(ts=list(range(1, 2001)))).encode()  # ~150 KB, well under the 2 MiB cap

    async def handler(req):
        resp = web.StreamResponse(headers={"Content-Type": "application/json"})
        await resp.prepare(req)
        for i in range(0, len(body), 16384):
            await resp.write(body[i:i + 16384])
            await asyncio.sleep(0.01)
        await resp.write_eof()
        return resp

    async def fn(feed):
        return await feed.candles("TCS", "D")

    out, hits = _local_yahoo(monkeypatch, handler, fn)
    assert len(out["bars"]) == 2000


def test_real_oversize_streamed_body_refused(monkeypatch):
    from aiohttp import web

    from ctb.market.india import MAX_BODY

    async def handler(req):
        resp = web.StreamResponse(headers={"Content-Type": "application/json"})
        await resp.prepare(req)
        chunk = b" " * 65536
        sent = 0
        try:
            await resp.write(json.dumps(chart()).encode())
            while sent < 3 * MAX_BODY:
                await resp.write(chunk)
                sent += len(chunk)
        except Exception:  # noqa: BLE001  client hung up
            pass
        return resp

    async def fn(feed):
        try:
            return await feed.candles("TCS", "D")
        except Exception as e:  # noqa: BLE001
            return e

    out, _ = _local_yahoo(monkeypatch, handler, fn)
    assert isinstance(out, Exception)


# ---------------------------------------------------------------- server endpoints
def _engine(tmp_path):
    from ctb.config import Settings
    from ctb.engine import Engine

    s = Settings()
    s.db_path = tmp_path / "t.db"
    s.trading_enabled = False
    return Engine(s)


def _run(engine, fn):
    from aiohttp.test_utils import TestClient, TestServer

    from ctb import server

    app = server.make_app(engine)
    app.on_startup.clear()
    app.on_cleanup.clear()

    async def main():
        async with TestClient(TestServer(app, host="127.0.0.1")) as client:
            return await fn(client)
    try:
        return asyncio.run(main())
    finally:
        engine.db.conn.close()


def _get(path, params=None, headers=None):
    async def go(client):
        r = await client.get(path, params=params, headers=headers or {})
        return r.status, await r.text()
    return go


def test_api_quotes_ok(tmp_path, clock):
    from ctb.market.india import SYMBOLS

    e = _engine(tmp_path)
    e.session = FakeSession()
    status, text = _run(e, _get("/api/in/quotes"))
    assert status == 200
    rows = strict_loads(text)
    assert isinstance(rows, list) and len(rows) == len(SYMBOLS)


def test_api_quotes_nan_inf_never_serialised(tmp_path, clock):
    def route(t):
        if t == "TCS.NS":
            return FakeResp(200, b'{"chart":{"result":[{"meta":{"regularMarketPrice":NaN,"previousClose":1}}]}}')
        if t == "INFY.NS":
            return FakeResp(200, b'{"chart":{"result":[{"meta":{"regularMarketPrice":5,"previousClose":Infinity,'
                                 b'"chartPreviousClose":-Infinity,"regularMarketTime":NaN}}]}}')
        if t == "ITC.NS":
            return FakeResp(200, b'{"chart":{"result":[{"meta":{"regularMarketPrice":1e999,"previousClose":1}}]}}')
        if t == "SBIN.NS":
            return FakeResp(200, b'{"chart":{"result":[{"meta":{"regularMarketPrice":1e-320,"previousClose":1e-320}}]}}')
        return chart()

    e = _engine(tmp_path)
    e.session = FakeSession(route)
    status, text = _run(e, _get("/api/in/quotes"))
    assert status == 200
    rows = {r["symbol"]: r for r in strict_loads(text)}
    assert "TCS" not in rows and "ITC" not in rows
    assert rows["INFY"]["prev_close"] is None and rows["INFY"]["change_pct"] is None and rows["INFY"]["ts"] == 0


def test_api_quotes_tiny_prev_close_no_inf(tmp_path, clock):
    """last/prev with a denormal prev_close overflows to inf; the response must stay strict JSON."""
    e = _engine(tmp_path)
    e.session = FakeSession(lambda t: chart(price=1e300, prev=1e-300))
    status, text = _run(e, _get("/api/in/quotes"))
    assert status == 200
    strict_loads(text)


def test_api_candles_nan_never_serialised(tmp_path, clock):
    body = (b'{"chart":{"result":[{"meta":{},"timestamp":[1,2,3],"indicators":{"quote":[{"open":[NaN,1,1],'
            b'"high":[1,Infinity,1],"low":[1,1,1],"close":[1,1,1],"volume":[NaN,-Infinity,7]}]}}]}}')
    e = _engine(tmp_path)
    e.session = FakeSession(lambda t: FakeResp(200, body))
    status, text = _run(e, _get("/api/in/candles", {"symbol": "TCS", "tf": "D"}))
    assert status == 200
    out = strict_loads(text)
    assert [b["time"] for b in out["bars"]] == [3] and out["bars"][0]["volume"] == 7


@pytest.mark.parametrize("sym", ["../", "%2e%2e", "..%2F..%2F", "RELIANCE;x", "reliance", "ＲＥＬＩＡＮＣＥ", "RELIANCE.NS",
                                 "^NSEI", "A" * 3000, "RELIANCE&tf=D", "NIFTY+50", "", "RELIANCE\u0000", "‮RELIANCE"])
def test_api_candles_unknown_symbol_400(tmp_path, sym, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()
    status, text = _run(e, _get("/api/in/candles", {"symbol": sym, "tf": "D"}))
    assert status == 400
    assert strict_loads(text) == {"error": "unknown symbol or timeframe"}
    assert e.session.calls == []


def test_api_candles_raw_query_injection(tmp_path, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()

    async def go(client):
        out = []
        for qs in ["symbol=..%2F..%2Fv7&tf=D", "symbol=RELIANCE%3Bx&tf=D", "symbol=%2e%2e&tf=D",
                   "symbol=RELIANCE&symbol=../x&tf=D", "symbol=TCS&tf=D&tf=../x"]:
            r = await client.get("/api/in/candles?" + qs)
            out.append((qs, r.status, await r.text()))
        return out

    for qs, status, text in _run(e, go):
        if qs.startswith("symbol=RELIANCE&symbol") or qs.startswith("symbol=TCS&tf=D&tf"):
            assert status == 200, qs  # first value wins and it is in the fixed list
        else:
            assert status == 400, qs
    for c in e.session.calls:
        u = URL(c["url"], encoded=True)
        assert u.host == "query1.finance.yahoo.com"
        assert unquote(u.raw_path.rsplit("/", 1)[-1]) in {"RELIANCE.NS", "TCS.NS"}


def test_api_candles_space_symbol(tmp_path, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()
    status, text = _run(e, _get("/api/in/candles", {"symbol": "NIFTY 50", "tf": "60"}))
    assert status == 200 and strict_loads(text)["symbol"] == "NIFTY 50"
    assert URL(e.session.calls[0]["url"], encoded=True).raw_path.endswith("/%5ENSEI")


@pytest.mark.parametrize("tf", ["1", "d", "W", "60m", " D", "1d", "5m", "-1", "999999999999999999999"])
def test_api_candles_bad_tf_400(tmp_path, tf, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()
    status, text = _run(e, _get("/api/in/candles", {"symbol": "TCS", "tf": tf}))
    assert status == 400 and set(strict_loads(text)) == {"error"} and e.session.calls == []


@pytest.mark.parametrize("tf", ["5", "15", "60", "D", None])
def test_api_candles_good_tf(tmp_path, tf, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()
    params = {"symbol": "TCS"} if tf is None else {"symbol": "TCS", "tf": tf}
    status, text = _run(e, _get("/api/in/candles", params))
    assert status == 200
    out = strict_loads(text)
    assert out["tf"] == (tf or "D") and set(out) >= {"symbol", "tf", "bars", "market_state"}
    for b in out["bars"]:
        assert set(b) == {"time", "open", "high", "low", "close", "volume"}


@pytest.mark.parametrize("kind", ["exception", "http_500", "error_object", "not_json", "redirect"])
def test_api_candles_upstream_failure_502(tmp_path, kind, clock):
    e = _engine(tmp_path)
    e.session = FakeSession(lambda t: MALFORMED[kind]())
    status, text = _run(e, _get("/api/in/candles", {"symbol": "TCS", "tf": "D"}))
    assert status == 502
    assert strict_loads(text) == {"error": "Indian market data is unavailable right now"}
    assert "yahoo" not in text.lower() and "boom" not in text


def test_api_quotes_all_fail_is_empty_list(tmp_path, clock):
    e = _engine(tmp_path)
    e.session = FakeSession(lambda t: OSError("down"))
    status, text = _run(e, _get("/api/in/quotes"))
    assert status == 200 and strict_loads(text) == []


@pytest.mark.parametrize("path,params", [("/api/in/quotes", None), ("/api/in/candles", {"symbol": "TCS", "tf": "D"})])
@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "localhost.evil.example"])
def test_api_in_host_guard(tmp_path, path, params, host, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()
    status, text = _run(e, _get(path, params, {"Host": host}))
    assert status == 421 and e.session.calls == []


@pytest.mark.parametrize("path", ["/api/in/quotes", "/api/in/candles"])
def test_api_in_post_cross_origin_refused(tmp_path, path, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()

    async def go(client):
        r = await client.post(path, data="{}", headers={"Content-Type": "application/json", "Origin": "https://evil.example"})
        return r.status
    assert _run(e, go) == 403 and e.session.calls == []


def test_api_in_no_cors_for_foreign_origin(tmp_path, clock):
    e = _engine(tmp_path)
    e.session = FakeSession()

    async def go(client):
        r = await client.get("/api/in/quotes", headers={"Origin": "https://evil.example"})
        return r.headers.get("Access-Control-Allow-Origin")
    assert _run(e, go) is None


def test_api_in_feed_cached_across_requests(tmp_path, clock):
    from ctb.market.india import SYMBOLS

    e = _engine(tmp_path)
    e.session = FakeSession()

    async def go(client):
        for _ in range(3):
            assert (await client.get("/api/in/quotes")).status == 200
    _run(e, go)
    assert len(e.session.calls) == len(SYMBOLS)
