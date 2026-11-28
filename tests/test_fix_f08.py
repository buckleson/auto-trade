"""F-08: CSP on text/html responses; nosniff + Referrer-Policy on every response; Host/Origin/JSON guards unchanged.

`security_headers` is the outermost middleware (order [security_headers, dev_cors, same_origin_only]), so the
guards' own 421/403/415 replies and router 404/405s must carry the headers too. Runs the real ctb.server.make_app
on an aiohttp test server bound to 127.0.0.1 (start-up hooks removed, so no network). NEXT_OUT points at tmp.
"""

from __future__ import annotations

import asyncio

import pytest

DEV = "http://localhost:3000"
INDEX_HTML = "<!doctype html><html><head><title>t</title></head><body>stub ui</body></html>"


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
    app.on_startup.clear()  # engine.start() would open network feeds
    app.on_cleanup.clear()

    async def main():
        async with TestClient(TestServer(app, host="127.0.0.1")) as client:
            return await asyncio.wait_for(fn(client), 30)
    try:
        return asyncio.run(main())
    finally:
        engine.db.conn.close()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("CTB_DEV_CORS", "CTB_HOST", "CTB_ALLOW_ANY_HOST"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def built_ui(tmp_path, monkeypatch):
    from ctb import server

    out = tmp_path / "out"
    (out / "_next" / "static").mkdir(parents=True)
    (out / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (out / "_next" / "static" / "app.js").write_text("console.log(1)\n", encoding="utf-8")
    (out / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    monkeypatch.setattr(server, "NEXT_OUT", out)
    return out


@pytest.fixture
def unbuilt_ui(tmp_path, monkeypatch):
    from ctb import server

    out = tmp_path / "empty-out"
    out.mkdir()
    monkeypatch.setattr(server, "NEXT_OUT", out)
    return out


def _self_origin(client) -> str:
    return f"http://{client.server.host}:{client.server.port}"


def _assert_base_headers(h) -> None:
    assert h.getall("X-Content-Type-Options", []) == ["nosniff"], h
    assert h.getall("Referrer-Policy", []) == ["no-referrer"], h


def _directives(csp: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in csp.split(";"):
        toks = part.split()
        if toks:
            assert toks[0].lower() not in out, f"duplicate directive {toks[0]}"
            out[toks[0].lower()] = toks[1:]
    return out


def _assert_strict_csp(csp: str | None) -> None:
    assert csp, "Content-Security-Policy missing"
    d = _directives(csp)
    assert d.get("frame-ancestors") == ["'none'"]
    assert d.get("object-src") == ["'none'"]
    assert d.get("base-uri") == ["'none'"]
    assert d.get("default-src") == ["'self'"]
    assert d.get("connect-src") == ["'self'"]
    assert d.get("form-action") == ["'self'"]
    for name, srcs in d.items():
        for src in srcs:
            assert src != "*" and "*" not in src, f"wildcard in {name}"
            assert not src.lower().startswith(("http:", "https:", "ws:", "wss:")), f"scheme source in {name}: {src}"
            assert src != "'unsafe-eval'", f"unsafe-eval in {name}"
    assert "'unsafe-inline'" in d.get("script-src", [])  # needed by the Next static export (documented)


# ---------------------------------------------------------------- the policy itself
def test_csp_constant_is_strict():
    from ctb import server

    _assert_strict_csp(server._CSP)
    assert "\n" not in server._CSP and "\r" not in server._CSP


def test_middleware_order_security_headers_outermost(tmp_path):
    from ctb import server

    engine = _engine(tmp_path)
    try:
        app = server.make_app(engine)
        names = [getattr(m, "__name__", repr(m)) for m in app.middlewares]
    finally:
        engine.db.conn.close()
    assert names == ["security_headers", "dev_cors", "same_origin_only"]


# ---------------------------------------------------------------- UI pages get the CSP
def test_index_built_ui_has_csp_and_base_headers(tmp_path, built_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get("/")
        return r.status, r.headers.copy(), await r.text()

    status, h, body = _run(engine, go)
    assert status == 200 and "stub ui" in body
    assert h.get("Content-Type", "").startswith("text/html")
    _assert_base_headers(h)
    _assert_strict_csp(h.get("Content-Security-Policy"))


def test_ui_not_built_503_page_has_csp(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get("/")
        return r.status, r.headers.copy(), await r.text()

    status, h, body = _run(engine, go)
    assert status == 503 and "not built" in body
    assert h.get("Content-Type", "").startswith("text/html")
    _assert_base_headers(h)
    _assert_strict_csp(h.get("Content-Security-Policy"))
    assert len(h.getall("Content-Security-Policy")) == 1


@pytest.mark.parametrize("ui", ["built_ui", "unbuilt_ui"])
def test_head_index_gets_headers(tmp_path, request, ui):
    request.getfixturevalue(ui)
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.head("/")
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == (200 if ui == "built_ui" else 503)
    _assert_base_headers(h)
    _assert_strict_csp(h.get("Content-Security-Policy"))


# ---------------------------------------------------------------- API / assets: nosniff, no-referrer
def test_api_health_json_has_nosniff(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get("/api/health")
        return r.status, r.headers.copy(), await r.json()

    status, h, body = _run(engine, go)
    assert status == 200 and body.get("ok") is True
    assert h.get("Content-Type", "").startswith("application/json")
    _assert_base_headers(h)


@pytest.mark.parametrize("path", ["/_next/static/app.js", "/favicon.ico"])
def test_static_assets_have_nosniff(tmp_path, built_ui, path):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get(path)
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == 200
    _assert_base_headers(h)


# ---------------------------------------------------------------- guard and error replies carry the headers
def test_bad_host_still_421_with_headers(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        g = await client.get("/api/health", headers={"Host": "evil.com"})
        i = await client.get("/", headers={"Host": "evil.com"})
        p = await client.post("/api/trading", json={"enabled": True}, headers={"Host": "evil.com"})
        return [(r.status, r.headers.copy()) for r in (g, i, p)]

    res = _run(engine, go)
    for status, h in res:
        assert status == 421
        _assert_base_headers(h)
    assert engine.s.trading_enabled is False


def test_cross_origin_post_still_403_with_headers(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", json={"enabled": True}, headers={"Origin": "http://evil.com"})
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == 403
    _assert_base_headers(h)
    assert "Access-Control-Allow-Origin" not in h
    assert engine.s.trading_enabled is False


def test_text_plain_post_still_415_with_headers(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", data='{"enabled": true}',
                              headers={"Origin": _self_origin(client), "Content-Type": "text/plain"})
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == 415
    _assert_base_headers(h)
    assert engine.s.trading_enabled is False


@pytest.mark.parametrize("path", ["/no-such-page", "/_next/static/missing.js", "/missing.png", "/_next/../../etc/passwd"])
def test_404s_have_nosniff(tmp_path, built_ui, path):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get(path)
        return r.status, r.headers.copy(), await r.text()

    status, h, body = _run(engine, go)
    assert status == 404
    assert "root:" not in body
    _assert_base_headers(h)


def test_405_has_nosniff(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/health", json={}, headers={"Origin": _self_origin(client)})
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == 405
    _assert_base_headers(h)


def test_cross_origin_websocket_403_has_nosniff(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get("/ws", headers={"Origin": "http://evil.com"})
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == 403
    _assert_base_headers(h)


def test_same_origin_websocket_still_connects(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        ws = await client.ws_connect("/ws", headers={"Origin": _self_origin(client)})
        await ws.send_str('{"op": "watch"}')
        await ws.close()
        return ws.closed

    assert _run(engine, go) is True


# ---------------------------------------------------------------- dev CORS keeps working, and also gets headers
def test_dev_cors_preflight_204_has_headers_and_acao(tmp_path, unbuilt_ui, monkeypatch):
    monkeypatch.setenv("CTB_DEV_CORS", "1")
    engine = _engine(tmp_path)

    async def go(client):
        o = await client.options("/api/trading", headers={"Origin": DEV, "Access-Control-Request-Method": "POST"})
        p = await client.post("/api/trading", json={"enabled": False}, headers={"Origin": DEV})
        return (o.status, o.headers.copy()), (p.status, p.headers.copy())

    (os_, oh), (ps, ph) = _run(engine, go)
    assert os_ == 204 and oh.get("Access-Control-Allow-Origin") == DEV
    assert ps == 200 and ph.get("Access-Control-Allow-Origin") == DEV
    _assert_base_headers(oh)
    _assert_base_headers(ph)
    assert engine.s.trading_enabled is False


def test_same_origin_json_post_still_works_and_has_headers(tmp_path, unbuilt_ui):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", json={"enabled": False}, headers={"Origin": _self_origin(client)})
        return r.status, r.headers.copy()

    status, h = _run(engine, go)
    assert status == 200
    _assert_base_headers(h)
    assert engine.s.trading_enabled is False
