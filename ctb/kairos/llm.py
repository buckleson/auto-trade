"""Any-LLM client: duck-types SystemOneClient but talks to a general chat model (Claude, OpenAI, Gemini,
Mistral) and asks it for System One shaped JSON.

- Fixed provider hosts only (ctb.models.LLM_PROVIDERS); the user picks a provider id, never a URL.
- The key goes in a request header only, never in the URL, logs, errors or responses.
- allow_redirects=False; bounded retries on the spec's retryable statuses.
- Answers are parsed tolerantly (code fences) but never repaired: ctb.kairos.parse.validate flags them.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import quote

import aiohttp

from ..models import LLM_PROVIDERS, MODELS, ModelSpec, llm_provider, valid_llm_model
from .client import KairosError, KairosResult, _error_from

SYSTEM = (
    "You are a calibrated forecasting engine for market data. You receive a JSON object with a market `state` and a set of "
    "`questions`. Answer EVERY question using only the evidence in the state. Reply with ONE JSON object and nothing else "
    '(no prose, no code fences): {"answers": {<question_id>: <answer>}}. Answer shapes by question type:\n'
    '- "noul" (yes/no): {"type":"noul","noul":p} where p is the probability in [0,1] that the "true" criterion holds.\n'
    '- "choice": {"type":"choice","choice":id,"probabilities":{id:p,...},"confidence":c}. Use every criteria id as a key, '
    "probabilities sum to 1, choice is the id with the highest probability, confidence in [0,1].\n"
    '- "score": {"type":"score","score":n,"probabilities":[p0,p1,...],"confidence":c}. One probability per criteria entry in order, '
    "summing to 1; score is the probability-weighted mean index (0 to len(criteria)-1).\n"
    "Never invent evidence that is not in the state."
)


def _retry_delay(ra, attempt: int) -> float:
    try:
        d = float(ra) if ra else -1.0
    except ValueError:
        d = -1.0
    return d if 0 <= d < float("inf") else 2.0 * attempt


class LLMClient:
    def __init__(self, spec: ModelSpec, session: aiohttp.ClientSession, *, timeout_s: float = 120, max_retries: int = 2,
                 api_key_getter=None, provider_getter=None, model_getter=None):
        self.spec = spec or MODELS["llm"]
        self.provider = self.spec.provider
        self.session = session
        self._key = api_key_getter or (lambda: self.spec.api_key)
        self._prov = provider_getter or llm_provider
        self._model = model_getter or (lambda: self.spec.model)
        self.timeout = aiohttp.ClientTimeout(total=timeout_s, connect=10)
        self.max_retries = max_retries

    @property
    def model(self) -> str:
        return self._model()

    @property
    def configured(self) -> bool:
        return bool(self._key())

    def _request(self, prov: str, model: str, key: str, user: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        url = LLM_PROVIDERS[prov]["url"].replace("{model}", quote(model, safe=""))
        h = {"Content-Type": "application/json"}
        if prov == "anthropic":
            h.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
            body: dict[str, Any] = {"model": model, "max_tokens": 4096, "temperature": 0, "system": SYSTEM,
                                    "messages": [{"role": "user", "content": user}]}
        elif prov == "gemini":
            h["x-goog-api-key"] = key
            body = {"systemInstruction": {"parts": [{"text": SYSTEM}]}, "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
        else:  # openai, mistral: chat completions
            h["Authorization"] = f"Bearer {key}"
            body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]}
        return url, h, body

    @staticmethod
    def _text(prov: str, data: Any) -> str:
        try:
            if prov == "anthropic":
                return "".join(b.get("text", "") for b in data["content"] if isinstance(b, dict) and b.get("type") == "text")
            if prov == "gemini":
                return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if isinstance(p, dict))
            c = data["choices"][0]["message"]["content"]
            return c if isinstance(c, str) else ""
        except (KeyError, IndexError, TypeError, AttributeError):
            return ""

    @staticmethod
    def _json(text: str) -> Any:
        t = text.strip()
        m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S | re.I)
        if m:
            t = m.group(1)
        try:
            return json.loads(t)
        except json.JSONDecodeError:
            return None

    async def ask(self, state: Any, questions: dict[str, Any], *, task_profile: str | None = None) -> KairosResult:
        key = self._key()
        spec = self.spec
        if not key:
            raise KairosError("not_configured", f"{spec.key_env} is not set")
        if not questions:
            raise KairosError("invalid_request", "no questions")
        if task_profile:
            raise KairosError("invalid_request", f"{spec.label} does not support task_profile={task_profile!r}")
        prov, model = self._prov(), self.model
        if prov not in LLM_PROVIDERS or not valid_llm_model(model):
            raise KairosError("invalid_request", "unknown LLM provider or invalid model id")
        user = json.dumps({"state": state, "questions": questions}, separators=(",", ":"), allow_nan=False)
        url, headers, body = self._request(prov, model, key, user)
        payload = json.dumps(body, separators=(",", ":"), allow_nan=False)
        if len(payload.encode()) > spec.max_payload_bytes:
            raise KairosError("payload_too_large", f"request exceeds the {spec.max_payload_bytes // 1024 // 1024} MiB limit")

        def scrub(s: str) -> str:
            return s.replace(key, "***")

        attempt = 0
        t0 = time.perf_counter()
        while True:
            attempt += 1
            try:
                async with self.session.post(url, data=payload, headers=headers, timeout=self.timeout, allow_redirects=False) as r:
                    text = await r.text()
                    try:
                        data = json.loads(text) if text else {}
                    except json.JSONDecodeError:
                        data = text
                    if r.status != 200:
                        err = _error_from(r.status, data, spec)
                        err.message = scrub(err.message)
                        err.args = (f"[{err.kind}] {err.message}",)
                        if err.retryable and attempt <= self.max_retries:
                            delay = _retry_delay(r.headers.get("Retry-After"), attempt)
                            await asyncio.sleep(min(delay, 30))
                            continue
                        raise err
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                if attempt <= self.max_retries:
                    await asyncio.sleep(2.0 * attempt)
                    continue
                raise KairosError("transport", scrub(type(exc).__name__)) from None
            break

        latency = (time.perf_counter() - t0) * 1000
        parsed = self._json(self._text(prov, data))
        if isinstance(parsed, dict) and isinstance(parsed.get("answers"), dict):
            answers = parsed["answers"]
        elif isinstance(parsed, dict) and all(isinstance(v, dict) for v in parsed.values()) and parsed:
            answers = parsed
        else:
            raise KairosError("malformed_response", "model reply is not the expected JSON answers object")
        usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
        return KairosResult(answers=answers, usage=usage, metadata={"model": model, "provider": prov},
                            latency_ms=latency, attempts=attempt, request_bytes=len(payload.encode()), raw={})
