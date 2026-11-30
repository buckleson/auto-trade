"""Classification models the harness can drive. Each is a System One style API:
POST {base_url}/v1/systemone with {"model", "state", "questions"} and typed answers back.

Adding a model = adding a ModelSpec here (and its key in .env). Everything downstream (questions,
validation, calibration, policy, evaluation) is model-agnostic; decisions, calibration weights and
runs are kept separate per model so one model's results never leak into another's.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

ALLOWED_MODEL_HOSTS = frozenset({"minara.cloud", "api.typesafe.ai"})


def check_base_url(url: str) -> str:
    """Return the normalised origin https://<host> or raise ValueError. Exact-host allowlist, no suffix match."""
    bad = ValueError("model base URL must be an https:// origin on an allowed host, without path, port or credentials")
    if not isinstance(url, str):
        raise bad
    try:
        p = urlsplit(url.strip())
        port = p.port
        host = (p.hostname or "").lower().rstrip(".")
    except ValueError:
        raise bad from None
    if (p.scheme != "https" or p.username is not None or p.password is not None or "@" in p.netloc
            or port not in (None, 443) or p.path not in ("", "/") or p.query or p.fragment
            or not host.isascii() or host not in ALLOWED_MODEL_HOSTS):
        raise bad
    return f"https://{host}"


def _env_base_url(var: str, default: str) -> str:
    raw = os.environ.get(var, "").strip()
    if not raw:
        return default
    try:
        return check_base_url(raw)
    except ValueError:
        print(f"warning: {var} is not an allowed model URL; using the default")
        return default


# "Any-LLM" backend: fixed provider hosts only (a key is never sent to a user-supplied URL).
# url may contain {model}; the model id is validated by valid_llm_model before it reaches a URL.
LLM_PROVIDERS: dict[str, dict[str, str]] = {
    "openai": {"label": "OpenAI", "url": "https://api.openai.com/v1/chat/completions", "model": "gpt-4.1-mini",
               "key_url": "https://platform.openai.com/api-keys"},
    "anthropic": {"label": "Claude", "url": "https://api.anthropic.com/v1/messages", "model": "claude-sonnet-5-5",
                  "key_url": "https://console.anthropic.com/settings/keys"},
    "gemini": {"label": "Gemini", "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
               "model": "gemini-2.5-flash", "key_url": "https://aistudio.google.com/apikey"},
    "mistral": {"label": "Mistral", "url": "https://api.mistral.ai/v1/chat/completions", "model": "mistral-small-latest",
                "key_url": "https://console.mistral.ai/api-keys"},
}


def llm_provider() -> str:
    p = os.environ.get("CTB_LLM_PROVIDER", "").strip().lower()
    if not p:
        return "openai"
    return p if p in LLM_PROVIDERS else ""  # unknown value: invalid, never silently another vendor


def valid_llm_model(model: str) -> bool:
    return isinstance(model, str) and 1 <= len(model) <= 80 and all(c.isascii() and (c.isalnum() or c in "._:-") for c in model)


@dataclass(frozen=True)
class ModelSpec:
    provider: str                 # stable id stored with every decision ("kairos", "jev")
    label: str                    # shown in the terminal
    vendor: str
    key_env: str                  # environment variable holding the API key
    base_url_env: str | None
    default_base_url: str
    model_env: str | None         # environment variable that may override the model id
    default_model: str
    max_questions: int | None     # hard limit per request, if the API has one
    max_payload_bytes: int
    retry_statuses: frozenset[int] = field(default_factory=frozenset)
    supports_news_return: bool = False  # Kairos-only task_profile for headline forecasts
    key_url: str = ""
    key_hint: str = ""

    @property
    def api_key(self) -> str:
        return os.environ.get(self.key_env, "").strip()

    @property
    def base_url(self) -> str:
        if not self.base_url_env:
            return self.default_base_url.rstrip("/")
        return _env_base_url(self.base_url_env, self.default_base_url.rstrip("/"))

    @property
    def model(self) -> str:
        raw = (os.environ.get(self.model_env, "") if self.model_env else "").strip()
        if self.provider == "llm":
            return raw if valid_llm_model(raw) else LLM_PROVIDERS.get(llm_provider(), LLM_PROVIDERS["openai"])["model"]
        return raw or self.default_model


MODELS: dict[str, ModelSpec] = {
    "kairos": ModelSpec(
        provider="kairos", label="Kairos", vendor="DMind via Minara Cloud",
        key_env="KAIROS_API_KEY", base_url_env="KAIROS_BASE_URL", default_base_url="https://minara.cloud",
        model_env=None, default_model="DMIND/Kairos",
        max_questions=8, max_payload_bytes=1024 * 1024,
        retry_statuses=frozenset({429, 502, 503, 504}), supports_news_return=True,
        key_url="https://minara.cloud",
        key_hint="The key must belong to a Kairos-enabled group with access to DMIND/Kairos.",
    ),
    "jev": ModelSpec(
        provider="jev", label="Jev", vendor="TypeSafe",
        key_env="TYPESAFE_API_KEY", base_url_env="TYPESAFE_BASE_URL", default_base_url="https://api.typesafe.ai",
        # pinned version by default: the jev-latest alias moves with releases, which would mix model
        # versions inside one evaluation. Override with CTB_JEV_MODEL (e.g. jev-latest).
        model_env="CTB_JEV_MODEL", default_model="jev-1.14.0",
        max_questions=None, max_payload_bytes=32 * 1024 * 1024,
        retry_statuses=frozenset({429, 529, 502, 503, 504}), supports_news_return=False,
        key_url="https://console.typesafe.ai/keys",
        key_hint="Create a key in the TypeSafe console. Requests are billed per input token.",
    ),
    "llm": ModelSpec(
        provider="llm", label="LLM", vendor="your own key (Claude, OpenAI, Gemini or Mistral)",
        key_env="CTB_LLM_API_KEY", base_url_env=None, default_base_url="",
        model_env="CTB_LLM_MODEL", default_model="",
        max_questions=None, max_payload_bytes=4 * 1024 * 1024,
        retry_statuses=frozenset({429, 500, 502, 503, 504, 529}), supports_news_return=False,
        key_hint="Paste one key and pick its provider.",
    ),
}


def get(provider: str) -> ModelSpec:
    if provider not in MODELS:
        raise ValueError(f"unknown model provider {provider!r}; choose one of {', '.join(MODELS)}")
    return MODELS[provider]
