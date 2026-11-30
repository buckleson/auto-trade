"""T1 any-LLM key: ctb/kairos/llm.py LLMClient, ctb/models.py LLM_PROVIDERS / MODELS["llm"], Engine.set_llm_key,
POST /api/keys/llm, POST /api/keys/llm/test, GET /api/keys "llm" entry, config default provider rule.

Offline only. HTTP is a scripted fake session (records every request), or a real aiohttp client against an
aiohttp test server bound to 127.0.0.1 with the provider URL pointed at it. save_env goes to a tmp .env.

Spec: docs/auto-trade/TASKS-llm-india.md "T1".
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from yarl import URL

ROOT = Path(__file__).resolve().parents[1]
KEY = "sk-TESTSECRET-0123456789abcdefXYZ"
PROVIDERS = ("openai", "anthropic", "gemini", "mistral")
HOSTS = {"openai": "api.openai.com", "anthropic": "api.anthropic.com",
         "gemini": "generativelanguage.googleapis.com", "mistral": "api.mistral.ai"}
DEFAULT_MODELS = {"openai": "gpt-4.1-mini", "anthropic": "claude-sonnet-5-5", "gemini": "gemini-2.5-flash",
                  "mistral": "mistral-small-latest"}
ENV_KEYS = ("CTB_LLM_API_KEY", "CTB_LLM_PROVIDER", "CTB_LLM_MODEL", "CTB_MODEL_PROVIDER", "KAIROS_API_KEY",
            "TYPESAFE_API_KEY", "CTB_DEV_CORS", "CTB_HOST", "CTB_ALLOW_ANY_HOST")

# small question set covering the three answer types
QS = {
    "q_noul": {"type": "noul", "instructions": "yes?"},
    "q_choice": {"type": "choice", "instructions": "pick", "criteria": {"a": "A", "b": "B", "c": "C"}},
    "q_score": {"type": "score", "instructions": "score", "criteria": ["0", "1", "2"]},
}
GOOD = {
    "q_noul": {"type": "noul", "noul": 0.7},
    "q_choice": {"type": "choice", "choice": "b", "probabilities": {"a": 0.2, "b": 0.5, "c": 0.3}, "confidence": 0.6},
    "q_score": {"type": "score", "score": 1.1, "probabilities": [0.2, 0.5, 0.3], "confidence": 0.5},
}


# ---------------------------------------------------------------- fakes
class FakeResp:
    def __init__(self, status=200, text="", headers=None):
        self.status = status
        self._text = text
        self.headers = headers or {}

    async def text(self):
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    """Scripted replies: each item is a FakeResp or an exception instance to raise from post()."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def post(self, url, *, data=None, headers=None, timeout=None, allow_redirects=True, **kw):
        self.calls.append({"url": str(url), "data": data, "headers": dict(headers or {}), "allow_redirects": allow_redirects,
                           "timeout": timeout, **kw})
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(r, BaseException):
            raise r
        return r


def reply_for(prov: str, content, *, raw: bool = False) -> str:
    """Provider-shaped 200 body whose model text is `content` (a str, or JSON-dumped)."""
    text = content if (raw or isinstance(content, str) or content is None) else json.dumps(content)
    if prov == "anthropic":
        return json.dumps({"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 3}})
    if prov == "gemini":
        return json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]})
    return json.dumps({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 3}})


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def sleeps(monkeypatch):
    """No real backoff waits: record the delays the client asks for."""
    from ctb.kairos import llm

    rec: list[float] = []

    async def fake_sleep(d):
        rec.append(d)

    monkeypatch.setattr(llm, "asyncio", SimpleNamespace(sleep=fake_sleep, TimeoutError=asyncio.TimeoutError))
    return rec


def _client(session, prov="openai", key=KEY, model=None, **kw):
    from ctb.kairos.llm import LLMClient
    from ctb.models import MODELS

    os.environ["CTB_LLM_PROVIDER"] = prov
    if key is not None:
        os.environ["CTB_LLM_API_KEY"] = key
    if model is not None:
        os.environ["CTB_LLM_MODEL"] = model
    return LLMClient(MODELS["llm"], session, **kw)


def _ask(client, state=None, qs=None, **kw):
    return asyncio.run(client.ask(state if state is not None else {"price": 1}, qs if qs is not None else QS, **kw))


def _no_secret(*texts):
    for t in texts:
        assert KEY not in str(t), f"secret leaked in: {str(t)[:200]}"


# ---------------------------------------------------------------- models.py
def test_models_llm_spec():
    from ctb.models import LLM_PROVIDERS, MODELS

    spec = MODELS["llm"]
    assert spec.provider == "llm" and spec.label == "LLM"
    assert spec.key_env == "CTB_LLM_API_KEY" and spec.model_env == "CTB_LLM_MODEL"
    assert spec.max_questions is None and spec.supports_news_return is False
    assert set(LLM_PROVIDERS) == set(PROVIDERS)
    for p in PROVIDERS:
        u = URL(LLM_PROVIDERS[p]["url"])
        assert u.scheme == "https" and u.host == HOSTS[p] and u.port == 443
        assert LLM_PROVIDERS[p]["model"] == DEFAULT_MODELS[p]
    assert "kairos" in MODELS and "jev" in MODELS  # older backends kept


@pytest.mark.parametrize("prov", PROVIDERS)
def test_default_model_per_provider(prov):
    from ctb.models import MODELS

    os.environ["CTB_LLM_PROVIDER"] = prov
    assert MODELS["llm"].model == DEFAULT_MODELS[prov]


def test_default_provider_when_unset_is_openai():
    from ctb.models import llm_provider

    assert llm_provider() == "openai"
    os.environ["CTB_LLM_PROVIDER"] = "  GEMINI "
    assert llm_provider() == "gemini"


@pytest.mark.parametrize("bad", ["../etc", "gpt?x=1", "gpt 4", "gpt/4", "a#b", "a%2e", "", "x" * 81, "gpt\n4", "gpt-é",
                                 "models/../../x", "gpt&key=1"])
def test_valid_llm_model_rejects(bad):
    from ctb.models import MODELS, valid_llm_model

    assert not valid_llm_model(bad)
    os.environ["CTB_LLM_MODEL"] = bad
    os.environ["CTB_LLM_PROVIDER"] = "gemini"
    assert MODELS["llm"].model == "gemini-2.5-flash"  # invalid env model falls back to the provider default


@pytest.mark.parametrize("good", ["gpt-4.1-mini", "claude-sonnet-5-5", "gemini-2.5-flash", "mistral-small-latest",
                                  "ft:gpt-4o:org:x", "a", "x" * 80])
def test_valid_llm_model_accepts(good):
    from ctb.models import valid_llm_model

    assert valid_llm_model(good)


def test_valid_llm_model_non_string():
    from ctb.models import valid_llm_model

    assert not valid_llm_model(None)
    assert not valid_llm_model(123)


# ---------------------------------------------------------------- request shape
@pytest.mark.parametrize("prov", PROVIDERS)
def test_request_shape_per_provider(prov, caplog, sleeps):
    caplog.set_level(logging.DEBUG)
    s = FakeSession([FakeResp(200, reply_for(prov, {"answers": GOOD}))])
    res = _ask(_client(s, prov))
    assert len(s.calls) == 1
    c = s.calls[0]
    u = URL(c["url"])
    assert u.scheme == "https" and u.host == HOSTS[prov]
    assert c["allow_redirects"] is False
    assert KEY not in c["url"] and not u.query
    assert KEY not in c["data"]
    body = json.loads(c["data"])
    h = c["headers"]
    if prov == "anthropic":
        assert h["x-api-key"] == KEY and h["anthropic-version"] == "2023-06-01"
        assert "Authorization" not in h
        assert u.path == "/v1/messages" and body["model"] == DEFAULT_MODELS[prov]
    elif prov == "gemini":
        assert h["x-goog-api-key"] == KEY and "Authorization" not in h
        assert u.path == f"/v1beta/models/{DEFAULT_MODELS[prov]}:generateContent"
        assert "model" not in body
    else:
        assert h["Authorization"] == f"Bearer {KEY}"
        assert u.path == "/v1/chat/completions" and body["model"] == DEFAULT_MODELS[prov]
    # exactly one header carries the key
    assert sum(KEY in v for v in h.values()) == 1
    assert res.answers == GOOD
    assert res.metadata == {"model": DEFAULT_MODELS[prov], "provider": prov}
    assert res.attempts == 1 and res.raw == {}
    _no_secret(caplog.text, res.metadata, res.usage)


@pytest.mark.parametrize("prov", PROVIDERS)
def test_prompt_carries_state_and_questions(prov, sleeps):
    s = FakeSession([FakeResp(200, reply_for(prov, {"answers": GOOD}))])
    _ask(_client(s, prov), state={"marker": "STATE-123"})
    assert "STATE-123" in s.calls[0]["data"] and "q_choice" in s.calls[0]["data"]


@pytest.mark.parametrize("model,path", [
    ("gemini-2.5-pro", "/v1beta/models/gemini-2.5-pro:generateContent"),
    ("tuned:abc", "/v1beta/models/tuned%3Aabc:generateContent"),
    ("..", "/v1beta/models/..:generateContent"),
    (".", "/v1beta/models/.:generateContent"),
])
def test_gemini_model_quoting(model, path, sleeps):
    s = FakeSession([FakeResp(200, reply_for("gemini", {"answers": GOOD}))])
    _ask(_client(s, "gemini", model=model))
    url = s.calls[0]["url"]
    u = URL(url, encoded=True)
    assert u.host == "generativelanguage.googleapis.com" and not u.query and not u.fragment
    assert u.raw_path == path
    # the model never climbs out of /v1beta/models/ after normalisation
    assert URL(url).path.startswith("/v1beta/models/")


@pytest.mark.parametrize("bad", ["../../v1/files", "x?key=1", "a b", "m#f", "a/b", "é"])
@pytest.mark.parametrize("prov", PROVIDERS)
def test_bad_model_from_getter_refused_before_network(prov, bad, sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, reply_for(prov, {"answers": GOOD}))])
    c = _client(s, prov)
    c._model = lambda: bad
    with pytest.raises(KairosError) as ei:
        _ask(c)
    assert ei.value.kind == "invalid_request"
    assert s.calls == []


def test_bad_model_from_env_uses_default(sleeps):
    s = FakeSession([FakeResp(200, reply_for("gemini", {"answers": GOOD}))])
    _ask(_client(s, "gemini", model="../../x?key=1"))
    assert URL(s.calls[0]["url"], encoded=True).raw_path == "/v1beta/models/gemini-2.5-flash:generateContent"


def test_unknown_provider_from_getter_refused(sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, "{}")])
    c = _client(s, "openai")
    c._prov = lambda: "evil"
    with pytest.raises(KairosError) as ei:
        _ask(c)
    assert ei.value.kind == "invalid_request" and s.calls == []


@pytest.mark.parametrize("env_prov", ["claude", "evil", "https://evil.example"])
def test_unknown_env_provider_never_sends_key_to_another_vendor(env_prov, sleeps):
    """A misspelt CTB_LLM_PROVIDER (e.g. 'claude', the UI label of anthropic) must not silently send the key to
    api.openai.com. llm_provider() maps unknown values to 'openai', so LLMClient.ask's own provider check is dead."""
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, reply_for("openai", {"answers": GOOD}))])
    c = _client(s, "openai")
    os.environ["CTB_LLM_PROVIDER"] = env_prov
    with pytest.raises(KairosError):
        _ask(c)
    assert s.calls == []


# ---------------------------------------------------------------- not configured / bad input
@pytest.mark.parametrize("key", ["", "   "])
def test_empty_key_not_configured(key, sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, "{}")])
    c = _client(s, "openai", key=key)
    assert c.configured is False
    with pytest.raises(KairosError) as ei:
        _ask(c)
    assert ei.value.kind == "not_configured" and s.calls == []


def test_no_questions_and_task_profile_rejected(sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, "{}")])
    c = _client(s)
    with pytest.raises(KairosError) as ei:
        asyncio.run(c.ask({}, {}))
    assert ei.value.kind == "invalid_request"
    with pytest.raises(KairosError) as ei:
        _ask(c, task_profile="news_return")
    assert ei.value.kind == "invalid_request"
    assert s.calls == []


def test_payload_too_large(sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, "{}")])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s), state={"blob": "x" * (4 * 1024 * 1024 + 10)})
    assert ei.value.kind == "payload_too_large" and s.calls == []


def test_spec_and_provider_attrs(sleeps):
    from ctb.models import MODELS

    c = _client(FakeSession([FakeResp(200, "{}")]), "mistral")
    assert c.spec is MODELS["llm"] and c.provider == "llm" and c.model == "mistral-small-latest" and c.configured


# ---------------------------------------------------------------- reply parsing
@pytest.mark.parametrize("prov", PROVIDERS)
@pytest.mark.parametrize("wrap", [
    lambda t: t,
    lambda t: f"```json\n{t}\n```",
    lambda t: f"```\n{t}\n```",
    lambda t: f"  ```JSON {t}```  \n",
    lambda t: f"\n\n{t}\n",
])
def test_fenced_and_plain_json(prov, wrap, sleeps):
    from ctb.kairos.parse import validate

    s = FakeSession([FakeResp(200, reply_for(prov, wrap(json.dumps({"answers": GOOD}))))])
    res = _ask(_client(s, prov))
    parsed, issues = validate(res.answers, QS)
    assert issues == [] and set(parsed) == set(QS)


@pytest.mark.parametrize("prov", PROVIDERS)
def test_bare_answers_object_accepted(prov, sleeps):
    s = FakeSession([FakeResp(200, reply_for(prov, GOOD))])
    assert _ask(_client(s, prov)).answers == GOOD


def test_real_question_set_roundtrip(sleeps):
    """A well-formed reply to the real perp-v2 question set passes parse.validate unchanged."""
    from ctb.kairos.parse import validate
    from ctb.kairos.questions import EXPECTED_TYPES, build_questions

    qs = build_questions(50, 100, 60)
    ans = {}
    for qid, q in qs.items():
        typ, opts = EXPECTED_TYPES.get(qid, (q["type"], None))
        if typ == "noul":
            ans[qid] = {"type": "noul", "noul": 0.4}
        elif typ == "choice":
            ids = opts or list(q["criteria"])
            p = {i: 1 / len(ids) for i in ids}
            ans[qid] = {"type": "choice", "choice": ids[0], "probabilities": p, "confidence": 0.3}
        else:
            n = opts or len(q["criteria"])
            ans[qid] = {"type": "score", "score": (n - 1) / 2, "probabilities": [1 / n] * n, "confidence": 0.3}
    s = FakeSession([FakeResp(200, reply_for("anthropic", {"answers": ans}))])
    res = _ask(_client(s, "anthropic"), qs=qs)
    parsed, issues = validate(res.answers, qs)
    assert issues == [] and set(parsed) == set(qs)


@pytest.mark.parametrize("bad,needle", [
    ({"q_choice": {"type": "choice", "choice": "a", "probabilities": {"a": 0.5, "b": 0.5, "c": 0.5}}}, "sum"),
    ({"q_choice": {"type": "choice", "choice": "a", "probabilities": {"a": 0.2, "b": 0.2, "c": 0.2}}}, "sum"),
    ({"q_choice": {"type": "choice", "choice": "a", "probabilities": {"a": "0.5", "b": 0.25, "c": 0.25}}}, "non-finite"),
    ({"q_choice": {"type": "choice", "choice": "z", "probabilities": {"a": 0.2, "b": 0.5, "c": 0.3}}}, "not an option"),
    ({"q_choice": {"type": "choice", "choice": "a", "probabilities": {"a": 0.2, "b": 0.5, "c": 0.3}}}, "argmax"),
    ({"q_choice": {"type": "choice", "choice": "a", "probabilities": [0.2, 0.5, 0.3]}}, "probabilities missing"),
    ({"q_noul": {"type": "noul", "noul": "0.7"}}, "noul not a probability"),
    ({"q_noul": {"type": "noul", "noul": 1.5}}, "noul not a probability"),
    ({"q_noul": {"type": "noul", "noul": True}}, "noul not a probability"),
    ({"q_noul": {"type": "choice", "noul": 0.5}}, "type"),
    ({"q_score": {"type": "score", "score": 7, "probabilities": [0.2, 0.5, 0.3]}}, "score out of range"),
    ({"q_score": {"type": "score", "score": 0.0, "probabilities": [0.2, 0.5, 0.3]}}, "prob-weighted mean"),
    ({"q_noul": "yes"}, "missing answer"),
])
def test_out_of_contract_answers_not_repaired(bad, needle, sleeps):
    """The client passes the model's answer through untouched; validate flags it."""
    from ctb.kairos.parse import validate

    answers = {**GOOD, **bad}
    s = FakeSession([FakeResp(200, reply_for("openai", {"answers": answers}))])
    res = _ask(_client(s, "openai"))
    assert res.answers == answers  # never repaired
    _, issues = validate(res.answers, QS)
    assert any(needle in i for i in issues), issues


def test_nan_in_reply_flagged_by_validate(sleeps):
    """Python's json accepts NaN; validate must still flag it."""
    from ctb.kairos.parse import validate

    text = '{"answers": {"q_noul": {"type": "noul", "noul": NaN}}}'
    s = FakeSession([FakeResp(200, reply_for("openai", text))])
    res = _ask(_client(s, "openai"))
    _, issues = validate(res.answers, {"q_noul": QS["q_noul"]})
    assert any("noul not a probability" in i for i in issues)


@pytest.mark.parametrize("prov", PROVIDERS)
@pytest.mark.parametrize("content", [None, "", "   ", "Sure! Here is the JSON: {}", "[1,2,3]", "42", '"str"', "null",
                                     "{}", '{"answers": 5}', '{"answers": "x"}', '{"a": 1}', "```json\n{not json}\n```",
                                     '{"answers": {"q_noul": 0.5}', "```json\n[]\n```"])
def test_malformed_model_text(prov, content, sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, reply_for(prov, content))])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s, prov))
    assert ei.value.kind == "malformed_response"
    _no_secret(ei.value, ei.value.message)


@pytest.mark.parametrize("prov", PROVIDERS)
@pytest.mark.parametrize("body", ["", "not json", "[]", "null", '{"choices": []}', '{"choices": [{"message": null}]}',
                                  '{"choices": [{"message": {"content": ["x"]}}]}', '{"content": "x"}',
                                  '{"content": [null, 5, {"type": "image"}]}', '{"candidates": []}',
                                  '{"candidates": [{"content": {"parts": null}}]}', '{"candidates": [{}]}'])
def test_malformed_provider_envelope(prov, body, sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(200, body)])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s, prov))
    assert ei.value.kind == "malformed_response"


def test_anthropic_multiple_text_blocks_joined(sleeps):
    txt = json.dumps({"answers": GOOD})
    body = json.dumps({"content": [{"type": "thinking", "thinking": "zzz"}, {"type": "text", "text": txt[:10]},
                                   {"type": "text", "text": txt[10:]}]})
    s = FakeSession([FakeResp(200, body)])
    assert _ask(_client(s, "anthropic")).answers == GOOD


# ---------------------------------------------------------------- HTTP errors, retries
@pytest.mark.parametrize("prov", PROVIDERS)
@pytest.mark.parametrize("status,kind", [(401, "auth"), (403, "auth"), (400, "invalid_request"), (404, "http_404")])
def test_non_retryable_errors(prov, status, kind, sleeps):
    from ctb.kairos.client import KairosError

    body = json.dumps({"error": {"message": f"Incorrect API key provided: {KEY}. You can find your key at ..."}})
    s = FakeSession([FakeResp(status, body)])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s, prov))
    e = ei.value
    assert e.kind == kind and e.status == status
    assert len(s.calls) == 1 and sleeps == []
    _no_secret(e, e.message, e.args, repr(e))


@pytest.mark.parametrize("status,kind", [(429, "rate_limited"), (500, "http_500"), (502, "upstream_unavailable"),
                                         (503, "upstream_unavailable"), (504, "upstream_unavailable"), (529, "overloaded")])
def test_retryable_bounded(status, kind, sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(status, json.dumps({"error": {"message": f"busy {KEY}"}}))])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s, "openai", max_retries=2))
    assert ei.value.kind == kind and ei.value.retryable
    assert len(s.calls) == 3  # 1 + 2 retries, never unbounded
    assert len(sleeps) == 2 and all(0 <= d <= 30 for d in sleeps)
    _no_secret(ei.value, ei.value.message, ei.value.args)


def test_retry_then_success(sleeps):
    s = FakeSession([FakeResp(429, "{}", {"Retry-After": "3"}), FakeResp(503, ""),
                     FakeResp(200, reply_for("mistral", {"answers": GOOD}))])
    res = _ask(_client(s, "mistral"))
    assert res.attempts == 3 and res.answers == GOOD
    assert sleeps[0] == 3.0


@pytest.mark.parametrize("ra,expected", [("100000", 30), ("0", 0.0), ("1.5", 1.5), ("abc", 2.0), ("-5", 2.0), ("", 2.0)])
def test_retry_after_capped(ra, expected, sleeps):
    s = FakeSession([FakeResp(429, "{}", {"Retry-After": ra}), FakeResp(200, reply_for("openai", {"answers": GOOD}))])
    _ask(_client(s, "openai"))
    assert sleeps == [expected]


@pytest.mark.parametrize("ra", ["1.2.3", "..", "1..", "Wed, 21 Oct 2015 07:28:00 GMT"])
def test_odd_retry_after_does_not_crash(ra, sleeps):
    """A Retry-After like '1.2.3' passes the `.replace('.', '').isdigit()` check, then float() raises ValueError,
    which escapes ask() as a bare ValueError instead of a retry / KairosError."""
    s = FakeSession([FakeResp(429, "{}", {"Retry-After": ra}), FakeResp(200, reply_for("openai", {"answers": GOOD}))])
    res = _ask(_client(s, "openai"))
    assert res.attempts == 2


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_not_followed(status, sleeps):
    from ctb.kairos.client import KairosError

    s = FakeSession([FakeResp(status, "", {"Location": "https://evil.example/steal"})])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s, "anthropic"))
    assert ei.value.kind == f"http_{status}" and not ei.value.retryable
    assert len(s.calls) == 1 and s.calls[0]["allow_redirects"] is False


@pytest.mark.parametrize("exc", [asyncio.TimeoutError(), "client_error", "conn_error"])
def test_timeouts_and_transport_errors_bounded(exc, sleeps):
    import aiohttp

    from ctb.kairos.client import KairosError

    if exc == "client_error":
        exc = aiohttp.ClientPayloadError(f"broken {KEY}")
    elif exc == "conn_error":
        exc = aiohttp.ClientConnectionError(f"cannot connect https://x/?k={KEY}")
    s = FakeSession([exc])
    with pytest.raises(KairosError) as ei:
        _ask(_client(s, "gemini", max_retries=2))
    e = ei.value
    assert e.kind == "transport" and len(s.calls) == 3 and len(sleeps) == 2
    assert e.__cause__ is None and e.__suppress_context__
    _no_secret(e, e.message, e.args, repr(e))


def test_timeout_configured(sleeps):
    s = FakeSession([FakeResp(200, reply_for("openai", {"answers": GOOD}))])
    _ask(_client(s, "openai", timeout_s=7))
    t = s.calls[0]["timeout"]
    assert t.total == 7 and t.connect == 10


# ---------------------------------------------------------------- real aiohttp against a local server
def _with_local_provider(monkeypatch, handler_routes, fn):
    """Point every provider URL at a local test server and run fn(real_session)."""
    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    from ctb import models

    async def main():
        app = web.Application()
        app.add_routes(handler_routes)
        async with TestServer(app, host="127.0.0.1") as srv:
            base = f"http://127.0.0.1:{srv.port}"
            for p in models.LLM_PROVIDERS:
                monkeypatch.setitem(models.LLM_PROVIDERS, p, {**models.LLM_PROVIDERS[p],
                                                               "url": base + "/" + p + ("/{model}" if p == "gemini" else "")})
            async with aiohttp.ClientSession() as sess:
                return await fn(sess)
    return asyncio.run(main())


def test_real_redirect_refused(monkeypatch, sleeps):
    from aiohttp import web

    from ctb.kairos.client import KairosError

    hits: list[str] = []

    async def first(req):
        hits.append("first")
        raise web.HTTPFound("/steal")

    async def steal(req):
        hits.append("steal")
        return web.json_response({"choices": [{"message": {"content": json.dumps({"answers": GOOD})}}]})

    async def fn(sess):
        c = _client(sess, "openai")
        with pytest.raises(KairosError) as ei:
            await c.ask({}, QS)
        return ei.value

    e = _with_local_provider(monkeypatch, [web.post("/openai", first), web.post("/steal", steal), web.get("/steal", steal)], fn)
    assert hits == ["first"] and e.kind == "http_302"


def test_real_key_header_and_not_in_url(monkeypatch, sleeps):
    from aiohttp import web

    seen: dict = {}

    async def gem(req):
        seen.update(url=str(req.url), headers=dict(req.headers), body=await req.text())
        return web.json_response({"candidates": [{"content": {"parts": [{"text": json.dumps({"answers": GOOD})}]}}]})

    async def fn(sess):
        return await _client(sess, "gemini").ask({}, QS)

    res = _with_local_provider(monkeypatch, [web.post("/gemini/{model}", gem)], fn)
    assert res.answers == GOOD
    assert seen["headers"]["x-goog-api-key"] == KEY
    assert KEY not in seen["url"] and KEY not in seen["body"]
    assert "Authorization" not in seen["headers"]


# ---------------------------------------------------------------- engine / server
def _engine(tmp_path):
    from ctb.config import Settings
    from ctb.engine import Engine

    s = Settings()
    s.db_path = tmp_path / "t.db"
    s.trading_enabled = False
    s.model_provider = "kairos"
    return Engine(s)


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """Route save_env (engine and server) to a tmp .env."""
    from ctb import engine as engine_mod, server
    from ctb.config import save_env as real_save_env

    f = tmp_path / ".env"
    f.write_text("# test\n", encoding="utf-8")
    calls: list[dict] = []

    def fake_save_env(updates, path=None):
        real_save_env(updates, path=f)  # raises on \r / \n before writing
        calls.append(dict(updates))

    monkeypatch.setattr(engine_mod, "save_env", fake_save_env)
    monkeypatch.setattr(server, "save_env", fake_save_env)
    return f, calls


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


def _post(path, body, raw=None):
    async def go(client):
        data = raw if raw is not None else json.dumps(body)
        r = await client.post(path, data=data, headers={"Content-Type": "application/json"})
        return r.status, await r.text()
    return go


def test_post_keys_llm_saves_and_tests(tmp_path, env_file, sleeps, caplog):
    caplog.set_level(logging.DEBUG)
    f, calls = env_file
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(200, reply_for("anthropic", {"answers": {"is_check": {"type": "noul", "noul": 0.9}}}))])
    status, text = _run(e, _post("/api/keys/llm", {"provider": " Anthropic ", "api_key": f"  {KEY}  ", "model": ""}))
    assert status == 200, text
    out = json.loads(text)
    assert out["ok"] is True and out["provider"] == "llm" and out["answer_noul"] == 0.9
    assert out["model"] == "claude-sonnet-5-5"
    assert calls == [{"CTB_LLM_API_KEY": KEY, "CTB_LLM_PROVIDER": "anthropic", "CTB_LLM_MODEL": ""}]
    assert f"CTB_LLM_API_KEY={KEY}" in f.read_text().splitlines()
    if sys.platform != "win32":  # Windows has no POSIX file modes
        assert oct(f.stat().st_mode & 0o777) == "0o600"
    c = e.session.calls[0]
    assert URL(c["url"]).host == "api.anthropic.com" and c["headers"]["x-api-key"] == KEY
    _no_secret(text, caplog.text)


def test_post_keys_llm_with_model(tmp_path, env_file, sleeps):
    f, calls = env_file
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(200, reply_for("gemini", {"answers": {"is_check": {"type": "noul", "noul": 1}}}))])
    status, text = _run(e, _post("/api/keys/llm", {"provider": "gemini", "api_key": KEY, "model": "gemini-2.5-pro"}))
    assert status == 200, text
    assert json.loads(text)["model"] == "gemini-2.5-pro"
    assert URL(e.session.calls[0]["url"]).path == "/v1beta/models/gemini-2.5-pro:generateContent"


@pytest.mark.parametrize("body", [
    {"provider": "evil", "api_key": KEY},
    {"provider": "", "api_key": KEY},
    {"provider": "https://evil.example", "api_key": KEY},
    {"provider": "openai", "api_key": ""},
    {"provider": "openai", "api_key": "   "},
    {"provider": "openai"},
    {"provider": "openai", "api_key": KEY, "model": "../x"},
    {"provider": "openai", "api_key": KEY, "model": "gpt?x=1"},
    {"provider": "openai", "api_key": KEY, "model": "gpt 4"},
    {"provider": "openai", "api_key": KEY, "model": 5},
    {"provider": "openai", "api_key": KEY, "model": ["gpt"]},
    {"provider": "openai", "api_key": "sk-a\nCTB_HOST=0.0.0.0"},
    {"provider": "openai", "api_key": "sk-a\rb"},
])
def test_post_keys_llm_rejects(tmp_path, env_file, body, sleeps):
    f, calls = env_file
    before = f.read_bytes()
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(200, "{}")])
    status, text = _run(e, _post("/api/keys/llm", body))
    assert status == 400, text
    assert set(json.loads(text)) == {"error"}
    assert calls == [] and f.read_bytes() == before and e.session.calls == []
    _no_secret(text)
    assert "CTB_LLM_API_KEY" not in os.environ


@pytest.mark.parametrize("raw", ["[]", '"x"', "null", "5"])
def test_post_keys_llm_non_object(tmp_path, env_file, raw):
    e = _engine(tmp_path)
    status, text = _run(e, _post("/api/keys/llm", None, raw=raw))
    assert status == 400 and env_file[1] == []


def test_post_keys_llm_auth_failure_reports_without_key(tmp_path, env_file, sleeps):
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(401, json.dumps({"error": {"message": f"Incorrect API key provided: {KEY}"}}))])
    status, text = _run(e, _post("/api/keys/llm", {"provider": "openai", "api_key": KEY}))
    assert status == 200
    out = json.loads(text)
    assert out["ok"] is False and out["error"].startswith("auth:")
    _no_secret(text)


def test_post_keys_llm_cross_origin_and_content_type(tmp_path, env_file):
    e = _engine(tmp_path)

    async def go(client):
        r1 = await client.post("/api/keys/llm", data=json.dumps({"provider": "openai", "api_key": KEY}),
                               headers={"Content-Type": "application/json", "Origin": "https://evil.example"})
        r2 = await client.post("/api/keys/llm", data=json.dumps({"provider": "openai", "api_key": KEY}),
                               headers={"Content-Type": "text/plain"})
        r3 = await client.post("/api/keys/llm/test", data="{}",
                               headers={"Content-Type": "application/json", "Host": "evil.example"})
        return r1.status, r2.status, r3.status
    assert _run(e, go) == (403, 415, 421)
    assert env_file[1] == []


def test_keys_llm_test_endpoint(tmp_path, env_file, sleeps):
    os.environ.update({"CTB_LLM_API_KEY": KEY, "CTB_LLM_PROVIDER": "mistral"})
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(200, reply_for("mistral", {"answers": {"is_check": {"type": "noul", "noul": 0.8}}}))])
    status, text = _run(e, _post("/api/keys/llm/test", {}))
    out = json.loads(text)
    assert status == 200 and out["ok"] is True and out["provider"] == "llm" and out["model"] == "mistral-small-latest"
    assert URL(e.session.calls[0]["url"]).host == "api.mistral.ai"
    _no_secret(text)


def test_keys_llm_test_without_key(tmp_path, env_file):
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(200, "{}")])
    status, text = _run(e, _post("/api/keys/llm/test", {}))
    assert status == 200 and json.loads(text)["ok"] is False and e.session.calls == []


def test_get_keys_llm_entry_never_shows_key(tmp_path):
    os.environ.update({"CTB_LLM_API_KEY": KEY, "CTB_LLM_PROVIDER": "gemini", "CTB_LLM_MODEL": "gemini-2.5-pro"})
    e = _engine(tmp_path)

    async def go(client):
        r = await client.get("/api/keys")
        return r.status, await r.text()
    status, text = _run(e, go)
    assert status == 200
    _no_secret(text)
    llm = json.loads(text)["llm"]
    assert llm["set"] is True and llm["hint"] == "…" + KEY[-4:]
    assert llm["provider"] == "gemini" and llm["model_id"] == "gemini-2.5-pro"
    assert set(llm["providers"]) == set(PROVIDERS)


def test_get_keys_llm_entry_unset(tmp_path):
    e = _engine(tmp_path)

    async def go(client):
        r = await client.get("/api/keys")
        return json.loads(await r.text())
    llm = _run(e, go)["llm"]
    assert llm["set"] is False and llm["provider"] == "openai" and llm["model_id"] == "gpt-4.1-mini"


def test_model_client_llm(tmp_path):
    from ctb.kairos.llm import LLMClient

    e = _engine(tmp_path)
    try:
        c = e._model_client("llm")
        assert isinstance(c, LLMClient) and c.spec.provider == "llm"
    finally:
        e.db.conn.close()


def test_set_model_llm(tmp_path, env_file, sleeps):
    from ctb.kairos.llm import LLMClient

    e = _engine(tmp_path)
    try:
        with pytest.raises(ValueError):  # no key yet
            asyncio.run(e.set_model("llm"))
        os.environ.update({"CTB_LLM_API_KEY": KEY, "CTB_LLM_PROVIDER": "anthropic"})
        out = asyncio.run(e.set_model("llm"))
        assert out["ok"] is True and out["model_provider"] == "llm" and out["model_id"] == "claude-sonnet-5-5"
        assert isinstance(e.kairos, LLMClient) and e.s.model_provider == "llm"
        assert env_file[1][-1] == {"CTB_MODEL_PROVIDER": "llm"}
        _no_secret(json.dumps(out, default=str))
        assert asyncio.run(e.set_model("llm"))["unchanged"] is True
    finally:
        e.db.conn.close()


def test_set_llm_key_rebuilds_active_client(tmp_path, env_file, sleeps):
    from ctb.kairos.llm import LLMClient

    e = _engine(tmp_path)
    try:
        e.s.model_provider = "llm"
        e.session = FakeSession([FakeResp(200, reply_for("openai", {"answers": {"is_check": {"type": "noul", "noul": 0.5}}}))])
        out = asyncio.run(e.set_llm_key("OPENAI", KEY, None))
        assert out["ok"] is True and isinstance(e.kairos, LLMClient)
        events = e.db.conn.execute("SELECT * FROM events").fetchall() if _has_events(e) else []
        _no_secret(json.dumps([list(r) for r in events], default=str))
    finally:
        e.db.conn.close()


def _has_events(e) -> bool:
    return bool(e.db.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'").fetchone())


# ---------------------------------------------------------------- config default provider (fresh process)
def _settings_provider(env: dict[str, str]) -> str:
    base = {k: v for k, v in os.environ.items() if k not in ENV_KEYS}
    base.update({"CTB_ENV_FILE": os.devnull, **env})
    out = subprocess.run([sys.executable, "-c", "from ctb.config import Settings; print(Settings().model_provider)"],
                         cwd=ROOT, env=base, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip().splitlines()[-1]


@pytest.mark.parametrize("env,expected", [
    ({}, "llm"),
    ({"CTB_LLM_API_KEY": KEY}, "llm"),
    ({"KAIROS_API_KEY": "k"}, "kairos"),
    ({"KAIROS_API_KEY": "   "}, "llm"),
    ({"CTB_MODEL_PROVIDER": "jev"}, "jev"),
    ({"CTB_MODEL_PROVIDER": " KAIROS "}, "kairos"),
    ({"CTB_MODEL_PROVIDER": "llm", "KAIROS_API_KEY": "k"}, "llm"),
    ({"CTB_MODEL_PROVIDER": ""}, "llm"),
])
def test_config_default_provider(env, expected):
    assert _settings_provider(env) == expected


@pytest.mark.parametrize("key", ["sk-ключ-0123456789", "sk-a\tb-0123456789"])
def test_real_odd_key_chars_fail_cleanly(monkeypatch, key, sleeps):
    """A pasted key with non-latin-1 or control characters must end as a KairosError (so test_model reports ok:false),
    never a bare exception (500) and never echo the key."""
    from aiohttp import web

    from ctb.kairos.client import KairosError

    async def ok(req):
        return web.json_response({"choices": [{"message": {"content": json.dumps({"answers": GOOD})}}]})

    async def fn(sess):
        c = _client(sess, "openai", key=key)
        try:
            return await c.ask({}, QS)
        except KairosError as e:
            return e
        except Exception as e:  # noqa: BLE001
            return ("bare", e)

    out = _with_local_provider(monkeypatch, [web.post("/openai", ok)], fn)
    assert not (isinstance(out, tuple) and out[0] == "bare"), f"bare exception escaped ask(): {out[1]!r}"
    if isinstance(out, KairosError):
        assert key not in str(out) and key not in out.message


def test_post_keys_llm_nul_byte_not_persisted(tmp_path, env_file, sleeps):
    """save_env only rejects CR/LF. A NUL in the key is written to .env, then os.environ.update raises ValueError
    (-> 400), but the .env file already holds it; on the next start load_dotenv's os.environ[...] = value raises
    'embedded null byte' at import time and the app cannot start."""
    f, calls = env_file
    before = f.read_bytes()
    e = _engine(tmp_path)
    e.session = FakeSession([FakeResp(200, "{}")])
    status, text = _run(e, _post("/api/keys/llm", {"provider": "openai", "api_key": "sk-abc\x00def-0123456789"}))
    assert status == 400, text
    assert f.read_bytes() == before, ".env was modified by a rejected key"
