"""F-02: `next dev` CORS origins only when CTB_DEV_CORS=1; Host/Origin/JSON guards unchanged.

Runs the real ctb.server.make_app on an aiohttp test server bound to 127.0.0.1 (engine start-up hooks removed,
so no network). The flag is read per request, so monkeypatch.setenv toggles it.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = "34be114"
DEV = "http://localhost:3000"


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
            return await fn(client)
    try:
        return asyncio.run(main())
    finally:
        engine.db.conn.close()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("CTB_DEV_CORS", "CTB_HOST", "CTB_ALLOW_ANY_HOST"):
        monkeypatch.delenv(k, raising=False)


def _self_origin(client) -> str:
    return f"http://{client.server.host}:{client.server.port}"


# ---------------------------------------------------------------- flag off
def test_dev_origin_post_refused_without_flag(tmp_path):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", json={"enabled": True}, headers={"Origin": DEV})
        return r.status, dict(r.headers)

    status, headers = _run(engine, go)
    assert status == 403
    assert "Access-Control-Allow-Origin" not in headers
    assert engine.s.trading_enabled is False


@pytest.mark.parametrize("origin", [DEV, "http://127.0.0.1:3000"])
def test_dev_origin_preflight_gets_no_acao_without_flag(tmp_path, origin):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.options("/api/trading", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
        return r.status, dict(r.headers)

    status, headers = _run(engine, go)
    assert "Access-Control-Allow-Origin" not in headers
    assert status != 204  # no dev preflight short-circuit


@pytest.mark.parametrize("value", ["true", "0", "", "yes", "1 ", " 1", "TRUE", "on"])
def test_flag_values_other_than_exact_1_are_off(tmp_path, monkeypatch, value):
    monkeypatch.setenv("CTB_DEV_CORS", value)
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", json={"enabled": False}, headers={"Origin": DEV})
        o = await client.options("/api/trading", headers={"Origin": DEV})
        return r.status, dict(r.headers), dict(o.headers)

    status, headers, oheaders = _run(engine, go)
    assert status == 403
    assert "Access-Control-Allow-Origin" not in headers and "Access-Control-Allow-Origin" not in oheaders


def test_dev_origin_websocket_refused_without_flag(tmp_path):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.get("/ws", headers={"Origin": DEV})
        return r.status

    assert _run(engine, go) == 403


def test_dev_origins_helper_reads_flag_each_call(monkeypatch):
    from ctb import server

    monkeypatch.delenv("CTB_DEV_CORS", raising=False)
    assert server._dev_origins() == set()
    assert not server._allowed_origin(DEV, "127.0.0.1:8800")
    monkeypatch.setenv("CTB_DEV_CORS", "1")
    assert server._dev_origins() == {"localhost:3000", "127.0.0.1:3000"}
    assert server._allowed_origin(DEV, "127.0.0.1:8800")
    monkeypatch.setenv("CTB_DEV_CORS", "0")
    assert server._dev_origins() == set()
    # same-origin is independent of the flag
    assert server._allowed_origin("http://127.0.0.1:8800", "127.0.0.1:8800")


# ---------------------------------------------------------------- flag on: unchanged dev behaviour
@pytest.mark.parametrize("origin", [DEV, "http://127.0.0.1:3000"])
def test_flag_on_restores_dev_cors(tmp_path, monkeypatch, origin):
    monkeypatch.setenv("CTB_DEV_CORS", "1")
    engine = _engine(tmp_path)

    async def go(client):
        o = await client.options("/api/trading", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
        p = await client.post("/api/trading", json={"enabled": False}, headers={"Origin": origin})
        g = await client.get("/api/health", headers={"Origin": origin})
        return (o.status, dict(o.headers)), (p.status, dict(p.headers)), (g.status, dict(g.headers))

    (os_, oh), (ps, ph), (gs, gh) = _run(engine, go)
    assert os_ == 204 and oh.get("Access-Control-Allow-Origin") == origin
    assert ps == 200 and ph.get("Access-Control-Allow-Origin") == origin
    assert gs == 200 and gh.get("Access-Control-Allow-Origin") == origin
    assert engine.s.trading_enabled is False


@pytest.mark.parametrize("origin", ["http://localhost:3000.evil.com", "http://evil.com", "http://localhost:3001",
                                    "null", "http://localhost"])
def test_flag_on_other_origins_still_refused(tmp_path, monkeypatch, origin):
    monkeypatch.setenv("CTB_DEV_CORS", "1")
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", json={"enabled": True}, headers={"Origin": origin})
        return r.status, dict(r.headers)

    status, headers = _run(engine, go)
    assert status == 403
    assert "Access-Control-Allow-Origin" not in headers
    assert engine.s.trading_enabled is False


# ---------------------------------------------------------------- regressions: guards untouched
@pytest.mark.parametrize("flag", [None, "1"])
def test_bad_host_is_421(tmp_path, monkeypatch, flag):
    if flag:
        monkeypatch.setenv("CTB_DEV_CORS", flag)
    engine = _engine(tmp_path)

    async def go(client):
        g = await client.get("/api/health", headers={"Host": "evil.com"})
        p = await client.post("/api/trading", json={"enabled": True}, headers={"Host": "evil.com", "Origin": DEV})
        return g.status, p.status

    assert _run(engine, go) == (421, 421)
    assert engine.s.trading_enabled is False


def test_same_origin_text_plain_post_is_415(tmp_path):
    engine = _engine(tmp_path)

    async def go(client):
        r = await client.post("/api/trading", data='{"enabled": true}',
                              headers={"Origin": _self_origin(client), "Content-Type": "text/plain"})
        return r.status

    assert _run(engine, go) == 415
    assert engine.s.trading_enabled is False


def test_same_origin_json_post_and_plain_get_work(tmp_path):
    engine = _engine(tmp_path)

    async def go(client):
        g = await client.get("/api/health")  # no Origin header
        p = await client.post("/api/trading", json={"enabled": False}, headers={"Origin": _self_origin(client)})
        return g.status, await g.json(), p.status, dict(g.headers)

    gs, gbody, ps, gh = _run(engine, go)
    assert gs == 200 and gbody.get("ok") is True
    assert ps == 200
    assert "Access-Control-Allow-Origin" not in gh


def test_env_example_documents_flag_commented_out():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    hits = [ln for ln in lines if "CTB_DEV_CORS" in ln]
    assert hits, "CTB_DEV_CORS line missing from .env.example"
    assert all(ln.lstrip().startswith("#") for ln in hits), "the flag must stay commented out by default"


def _git_show(path: str) -> str | None:
    if not shutil.which("git"):
        return None
    r = subprocess.run(["git", "show", f"{BASE}:{path}"], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    return r.stdout if r.returncode == 0 else None


def test_host_guard_and_421_415_branches_unchanged_since_base():
    import inspect

    from ctb import server

    base = _git_show("ctb/server.py")
    if base is None:
        pytest.skip(f"git or commit {BASE} not available")
    assert inspect.getsource(server._allowed_host) in base
    assert inspect.getsource(server.same_origin_only) in base
    cur = (ROOT / "ctb" / "server.py").read_text(encoding="utf-8")
    for ln in base.splitlines():
        if any(t in ln for t in ("421)", "415)", "_allowed_host(", "LOCAL_HOSTNAMES =", "cross-origin websocket refused")):
            assert ln in cur, f"guard line changed: {ln.strip()}"
