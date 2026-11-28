"""F-01: model base URL must be an https origin on an exact-host allowlist, on every path that sets it.

Offline only: fake keys, tmp .env, the aiohttp test server binds 127.0.0.1, no external hosts.

Plan note: FIXES.md F-01 says `"   "` via the API is "treated as no base_url (keeps current), not crash".
The merged code (server.py `body.get("base_url") or None` -> engine.set_kairos_key `if base_url:`) passes the
whitespace string to check_base_url, which rejects it with 400. The test below asserts the plan's behaviour.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ctb.models import ALLOWED_MODEL_HOSTS, MODELS, _env_base_url, check_base_url

ROOT = Path(__file__).resolve().parents[1]
CYR_I = "і"  # Cyrillic small letter byelorussian-ukrainian i, looks like "i"


# ---------------------------------------------------------------- check_base_url: accept + normalise
@pytest.mark.parametrize("url,expected", [
    ("https://minara.cloud", "https://minara.cloud"),
    ("https://minara.cloud/", "https://minara.cloud"),
    ("HTTPS://MINARA.CLOUD", "https://minara.cloud"),
    ("https://api.typesafe.ai", "https://api.typesafe.ai"),
    ("https://api.typesafe.ai/", "https://api.typesafe.ai"),
    ("https://minara.cloud.", "https://minara.cloud"),          # trailing dot stripped, normalised
    ("https://minara.cloud:443", "https://minara.cloud"),       # explicit default port allowed, dropped
    ("  https://minara.cloud/  ", "https://minara.cloud"),      # surrounding whitespace stripped
])
def test_check_base_url_accepts_and_normalises(url, expected):
    assert check_base_url(url) == expected


def test_allowlist_is_exactly_the_two_model_hosts():
    assert ALLOWED_MODEL_HOSTS == frozenset({"minara.cloud", "api.typesafe.ai"})


def _punycode_lookalike() -> str:
    return "https://xn--" + f"m{CYR_I}nara".encode("punycode").decode("ascii") + ".cloud"


# ---------------------------------------------------------------- check_base_url: reject
REJECT = [
    "http://minara.cloud",
    "https://good@evil.com",
    "https://minara.cloud@evil.com",
    "https://user:pw@minara.cloud",
    "https://:pw@minara.cloud",
    "https://@minara.cloud",
    "https://evil.com/minara.cloud",
    "https://minara.cloud.evil.com",
    "https://evilminara.cloud",
    "https://api.typesafe.ai.evil.com",
    "https://typesafe.ai",
    "https://minara.cloud:8443",
    "https://minara.cloud:0",
    "https://minara.cloud:abc",
    "https://minara.cloud:99999",
    "https://minara.cloud/v1",
    "https://minara.cloud//",
    "https://minara.cloud?x=1",
    "https://minara.cloud#f",
    f"https://m{CYR_I}nara.cloud",
    "https://ｍinara.cloud",  # fullwidth m
    _punycode_lookalike(),
    "",
    "   ",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "//minara.cloud",
    "minara.cloud",
    "https:minara.cloud",
    "https:///minara.cloud",
    "https://[::1]",
    "https://127.0.0.1",
    "https://minara.cloud\\@evil.com",
    "https://minara.cloud:443@evil.com",
    "https://minara.cloud%2F",
    "wss://minara.cloud",
    "ftp://minara.cloud",
]


@pytest.mark.parametrize("url", REJECT)
def test_check_base_url_rejects(url):
    with pytest.raises(ValueError) as ei:
        check_base_url(url)
    assert "evil" not in str(ei.value)  # fixed message, never echoes the input


@pytest.mark.parametrize("bad", [None, 123, b"https://minara.cloud", ["https://minara.cloud"]])
def test_check_base_url_non_string_raises_value_error(bad):
    with pytest.raises(ValueError):
        check_base_url(bad)  # type: ignore[arg-type]


def test_engine_no_longer_uses_prefix_check():
    src = (ROOT / "ctb" / "engine.py").read_text(encoding="utf-8")
    assert not re.search(r'startswith\("https://"\)', src)
    assert "check_base_url(" in src


def test_no_raw_env_reads_of_model_base_urls():
    """Every env path that sets a model URL goes through _env_base_url/check_base_url."""
    hits = []
    for f in (ROOT / "ctb").rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"environ(?:\.get\(|\[)\s*[\"'](KAIROS|TYPESAFE)_BASE_URL", text):
            hits.append(f"{f.relative_to(ROOT)}:{text[:m.start()].count(chr(10)) + 1}")
        if re.search(r"environ\.get\(\s*self\.base_url_env", text):
            hits.append(f"{f.relative_to(ROOT)}: raw base_url_env read")
    assert hits == []
    cfg = (ROOT / "ctb" / "config.py").read_text(encoding="utf-8")
    assert re.search(r'kairos_base_url:\s*str\s*=\s*_env_base_url\(\s*"KAIROS_BASE_URL"', cfg)


# ---------------------------------------------------------------- env / .env overrides
def test_env_override_bad_values_fall_back_with_warning(monkeypatch, capsys):
    monkeypatch.setenv("KAIROS_BASE_URL", "http://evil")
    monkeypatch.setenv("TYPESAFE_BASE_URL", "https://evil.com")
    assert MODELS["kairos"].base_url == "https://minara.cloud"
    assert MODELS["jev"].base_url == "https://api.typesafe.ai"
    out = capsys.readouterr()
    text = out.out + out.err
    assert "KAIROS_BASE_URL" in text and "TYPESAFE_BASE_URL" in text
    assert "evil" not in text  # the variable is named, its value is not printed


def test_env_override_good_values_are_normalised(monkeypatch, capsys):
    monkeypatch.setenv("KAIROS_BASE_URL", "HTTPS://MINARA.CLOUD/")
    monkeypatch.setenv("TYPESAFE_BASE_URL", " https://api.typesafe.ai ")
    assert MODELS["kairos"].base_url == "https://minara.cloud"
    assert MODELS["jev"].base_url == "https://api.typesafe.ai"
    assert "warning" not in capsys.readouterr().out.lower()


def test_env_unset_or_blank_uses_default_silently(monkeypatch, capsys):
    monkeypatch.delenv("KAIROS_BASE_URL", raising=False)
    monkeypatch.setenv("TYPESAFE_BASE_URL", "   ")
    assert MODELS["kairos"].base_url == "https://minara.cloud"
    assert MODELS["jev"].base_url == "https://api.typesafe.ai"
    assert _env_base_url("KAIROS_BASE_URL", "https://minara.cloud") == "https://minara.cloud"
    assert capsys.readouterr().out == ""


def _import_settings_in_subprocess(tmp_path, value: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CTB_", "KAIROS_", "TYPESAFE_", "BYBIT_"))}
    env.update({"CTB_ENV_FILE": os.devnull, "KAIROS_BASE_URL": value, "PYTHONDONTWRITEBYTECODE": "1"})
    code = "from ctb.config import Settings; print('URL=' + Settings().kairos_base_url)"
    return subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("value,expected,warned", [
    ("http://evil", "https://minara.cloud", True),
    ("https://minara.cloud.evil.com", "https://minara.cloud", True),
    ("HTTPS://MINARA.CLOUD/", "https://minara.cloud", False),
])
def test_config_kairos_base_url_env_is_checked_at_import(tmp_path, value, expected, warned):
    """config.py:155 evaluates at import, so check it in a fresh interpreter; a bad value must not crash start-up."""
    r = _import_settings_in_subprocess(tmp_path, value)
    assert r.returncode == 0, r.stderr[-2000:]
    assert f"URL={expected}" in r.stdout.splitlines()
    both = r.stdout + r.stderr
    assert ("KAIROS_BASE_URL" in both) == warned
    assert "evil" not in both


# ---------------------------------------------------------------- API: POST /api/keys/kairos
def _engine(tmp_path):
    from ctb.config import Settings
    from ctb.engine import Engine

    s = Settings()
    s.db_path = tmp_path / "t.db"
    s.model_provider = "kairos"
    s.kairos_base_url = "https://minara.cloud"
    return Engine(s)


def _app(engine):
    from ctb import server

    app = server.make_app(engine)
    app.on_startup.clear()  # engine.start() would open network feeds
    app.on_cleanup.clear()
    return app


def _run(engine, fn):
    from aiohttp.test_utils import TestClient, TestServer

    async def main():
        async with TestClient(TestServer(_app(engine), host="127.0.0.1")) as client:
            return await fn(client)
    try:
        return asyncio.run(main())
    finally:
        engine.db.conn.close()


@pytest.fixture
def keys_env(tmp_path, monkeypatch):
    """Route save_env to a tmp .env and record calls; restore env vars save_env touches."""
    import ctb.engine as engine_mod
    from ctb.config import save_env as real_save_env

    for k in ("CTB_HOST", "CTB_ALLOW_ANY_HOST", "CTB_DEV_CORS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("KAIROS_API_KEY", "old-k")
    monkeypatch.setenv("KAIROS_BASE_URL", "https://minara.cloud")
    env_file = tmp_path / ".env"
    env_file.write_text("# test\nKAIROS_API_KEY=old-k\n", encoding="utf-8")
    calls: list[dict] = []

    def fake_save_env(updates, path=None):
        calls.append(dict(updates))
        real_save_env(updates, path=env_file)

    monkeypatch.setattr(engine_mod, "save_env", fake_save_env)
    return env_file, calls


def _stub_test_model(monkeypatch, engine):
    seen = []

    async def stub(provider=None):
        seen.append(provider)
        return {"ok": True, "stub": provider}

    monkeypatch.setattr(engine, "test_model", stub)
    return seen


BAD_API_URLS = ["http://evil", "https://evil.com", "https://minara.cloud@evil.com", "https://minara.cloud/v1",
                "javascript:alert(1)", "https://minara.cloud:8443", 123, ["https://minara.cloud"]]


@pytest.mark.parametrize("bad", BAD_API_URLS)
def test_api_rejects_bad_base_url_with_400_and_saves_nothing(tmp_path, monkeypatch, keys_env, bad):
    env_file, calls = keys_env
    before = env_file.read_text(encoding="utf-8")
    engine = _engine(tmp_path)
    seen = _stub_test_model(monkeypatch, engine)

    async def go(client):
        r = await client.post("/api/keys/kairos", json={"api_key": "kkkkkkkk1234", "base_url": bad})
        return r.status, await r.json()

    status, body = _run(engine, go)
    assert status == 400 and "error" in body
    assert calls == []  # save_env not called
    assert env_file.read_text(encoding="utf-8") == before
    assert engine.s.kairos_base_url == "https://minara.cloud"
    assert seen == []
    assert "kkkkkkkk1234" not in str(body)


def test_api_accepts_good_base_url_normalises_and_saves(tmp_path, monkeypatch, keys_env):
    env_file, calls = keys_env
    engine = _engine(tmp_path)
    seen = _stub_test_model(monkeypatch, engine)

    async def go(client):
        r = await client.post("/api/keys/kairos", json={"api_key": "kkkkkkkk1234", "base_url": "HTTPS://MINARA.CLOUD/"})
        k = await client.get("/api/keys")
        return r.status, await r.json(), k.status, await k.text()

    status, body, kstatus, ktext = _run(engine, go)
    assert status == 200 and body == {"ok": True, "stub": "kairos"}
    assert calls == [{"KAIROS_API_KEY": "kkkkkkkk1234", "KAIROS_BASE_URL": "https://minara.cloud"}]
    text = env_file.read_text(encoding="utf-8")
    assert "KAIROS_BASE_URL=https://minara.cloud" in text and "KAIROS_API_KEY=kkkkkkkk1234" in text
    assert engine.s.kairos_base_url == "https://minara.cloud"
    assert engine.kairos.url == "https://minara.cloud/v1/systemone"
    assert seen == ["kairos"]  # test_model("kairos") still called
    # /api/keys still shows base_url (and never the key itself)
    assert kstatus == 200
    import json as _json
    keys = _json.loads(ktext)
    assert keys["kairos"]["base_url"] == "https://minara.cloud"
    assert keys["jev"]["base_url"] == "https://api.typesafe.ai"
    assert "kkkkkkkk1234" not in ktext


@pytest.mark.parametrize("empty", ["", None, "   ", False, "\t\n", "   "])
def test_api_empty_base_url_keeps_current(tmp_path, monkeypatch, keys_env, empty):
    """Plan: "", "   ", None via API -> treated as no base_url (keeps current), not crash."""
    env_file, calls = keys_env
    engine = _engine(tmp_path)
    seen = _stub_test_model(monkeypatch, engine)

    async def go(client):
        r = await client.post("/api/keys/kairos", json={"api_key": "kkkkkkkk1234", "base_url": empty})
        return r.status, await r.json()

    status, body = _run(engine, go)
    assert status == 200, body
    assert calls == [{"KAIROS_API_KEY": "kkkkkkkk1234"}]
    assert "KAIROS_BASE_URL" not in env_file.read_text(encoding="utf-8")
    assert engine.s.kairos_base_url == "https://minara.cloud"
    assert seen == ["kairos"]


@pytest.mark.parametrize("bad", [0, [], {}, 123])
def test_api_non_string_base_url_rejected(tmp_path, monkeypatch, keys_env, bad):
    env_file, calls = keys_env
    engine = _engine(tmp_path)
    _stub_test_model(monkeypatch, engine)
    before = env_file.read_text(encoding="utf-8") if env_file.exists() else None

    async def go(client):
        r = await client.post("/api/keys/kairos", json={"api_key": "kkkkkkkk1234", "base_url": bad})
        return r.status

    assert _run(engine, go) == 400
    assert calls == []
    assert (env_file.read_text(encoding="utf-8") if env_file.exists() else None) == before


def test_api_missing_base_url_field_keeps_current(tmp_path, monkeypatch, keys_env):
    env_file, calls = keys_env
    engine = _engine(tmp_path)
    _stub_test_model(monkeypatch, engine)

    async def go(client):
        r = await client.post("/api/keys/kairos", json={"api_key": "kkkkkkkk1234"})
        return r.status

    assert _run(engine, go) == 200
    assert calls == [{"KAIROS_API_KEY": "kkkkkkkk1234"}]


# ---------------------------------------------------------------- client: no redirects
class _Resp:
    def __init__(self, status: int):
        self.status = status
        self.headers = {"Location": "https://evil.example/steal"}

    async def text(self):
        return ""


class _CM:
    def __init__(self, resp):
        self.resp = resp

    async def __aenter__(self):
        return self.resp

    async def __aexit__(self, *exc):
        return False


class _Session:
    def __init__(self, status: int):
        self.status = status
        self.calls: list[tuple[str, dict]] = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return _CM(_Resp(self.status))


Q1 = {"q": {"type": "noul", "instructions": "x"}}


@pytest.mark.parametrize("provider", ["kairos", "jev"])
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_client_posts_without_following_redirects(monkeypatch, provider, status):
    monkeypatch.delenv("KAIROS_BASE_URL", raising=False)
    monkeypatch.delenv("TYPESAFE_BASE_URL", raising=False)
    from ctb.kairos.client import KairosError, SystemOneClient

    sess = _Session(status)
    client = SystemOneClient(MODELS[provider], sess, api_key_getter=lambda: "k", max_retries=2)  # type: ignore[arg-type]
    with pytest.raises(KairosError) as ei:
        asyncio.run(client.ask({}, Q1))
    assert ei.value.status == status
    assert len(sess.calls) == 1  # no second request, no retry to the redirect target
    url, kw = sess.calls[0]
    assert kw.get("allow_redirects") is False
    assert url == f"{MODELS[provider].default_base_url}/v1/systemone"


def test_client_does_not_replay_bearer_to_redirect_target_real_http():
    """Real aiohttp client against a 127.0.0.1 server that answers 302 -> /steal."""
    import aiohttp
    from aiohttp import web

    from ctb.kairos.client import KairosError, SystemOneClient

    stolen: list[str | None] = []

    async def redirect(_req):
        raise web.HTTPFound("/steal")

    async def steal(req):
        stolen.append(req.headers.get("Authorization"))
        return web.json_response({"answers": {}})

    async def run():
        app = web.Application()
        app.router.add_post("/v1/systemone", redirect)
        app.router.add_route("*", "/steal", steal)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with aiohttp.ClientSession() as session:
                client = SystemOneClient(MODELS["kairos"], session, base_url=f"http://127.0.0.1:{port}",
                                         api_key_getter=lambda: "k")
                with pytest.raises(KairosError) as ei:
                    await client.ask({}, Q1)
                return ei.value
        finally:
            await runner.cleanup()

    err = asyncio.run(run())
    assert err.status == 302
    assert stolen == []
