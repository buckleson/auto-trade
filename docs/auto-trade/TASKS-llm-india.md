# Tasks: any-LLM key, and Crypto / India market switch

YAGNI. Base: `master`. Do not weaken the security fixes F-01..F-19 (host allowlist, CSP, 0600 files, env allowlist, Host/Origin guards).

## T1. Any-LLM key (replaces the "Kairos signal" key in the UI)

Goal: the user pastes ONE key from Claude (Anthropic), OpenAI, Gemini or Mistral, picks the provider, and the harness uses it for its decisions.

Backend
- New `ctb/kairos/llm.py`: `LLMClient` that duck-types `SystemOneClient` (`spec`, `provider`, `model`, `configured`, `async ask(state, questions, *, task_profile=None) -> KairosResult`, same `KairosError` kinds, bounded retries on 429/5xx, `allow_redirects=False`, key never logged).
- It turns `(state, questions)` into one chat prompt and asks for JSON only, in the System One answer shape that `ctb/kairos/parse.validate` already checks: `noul` -> `{"type":"noul","noul":p}`; `choice` -> `{"type":"choice","choice":id,"probabilities":{id:p},"confidence":c}`; `score` -> `{"type":"score","score":n,"probabilities":[...]}`. Read `ctb/kairos/questions.py` and `parse.py` for the exact shapes. Parse tolerantly (strip code fences), but never repair out-of-contract answers: let `validate` flag them.
- Provider table, fixed hosts only (no user-supplied URL, so a key can never be sent to an arbitrary host):
  - openai: `https://api.openai.com/v1/chat/completions`, Bearer, default model `gpt-4.1-mini`
  - anthropic: `https://api.anthropic.com/v1/messages`, headers `x-api-key` + `anthropic-version: 2023-06-01`, default model `claude-sonnet-5-5`
  - gemini: `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`, key in header `x-goog-api-key` (never in the URL), default `gemini-2.5-flash`
  - mistral: `https://api.mistral.ai/v1/chat/completions`, Bearer, default `mistral-small-latest`
- `ctb/models.py`: add `MODELS["llm"]` (`provider="llm"`, label "LLM", `key_env="CTB_LLM_API_KEY"`, model env `CTB_LLM_MODEL`, provider env `CTB_LLM_PROVIDER`, `max_questions=None`, `supports_news_return=False`). Add the four hosts to the allowlist used by the F-18 host-baseline test. Keep Kairos and Jev backends working (do not delete).
- `engine.py` / `server.py`: `POST /api/keys/llm {provider, api_key, model?}` (validate provider in the table, strip, reject empty), saved via `save_env`, then `test_model("llm")`; `POST /api/keys/llm/test`; `GET /api/keys` gets an `llm` entry (`key_hint`, provider, model id; never the key). `_model_client("llm")` returns `LLMClient`. Default `CTB_MODEL_PROVIDER` stays whatever is saved, but if no key is set anywhere a fresh install defaults to "llm".
- `set_model`, `test_model`, health/log lines must work for "llm".

Frontend (`web-next`)
- `components/Modals.tsx` keys modal: replace the Kairos card with an "LLM" card: provider `<select>` (Claude, OpenAI, Gemini, Mistral), key input (password), optional model id, Save and Test buttons, link to each provider's key page. Keep the Jev card and Bybit cards. `components/ui.tsx` `ModelLogo` and `lib/store.ts` label fallback must not break for "llm". The "Kairos signal" wording in the UI becomes "LLM".
- All links go through `safeKeysUrl`.

## T2. Crypto / India market switch

Goal: a small button in the top bar. Pressed, the main screen shows Indian stocks (NSE) instead of crypto; pressed again, back to crypto. Prices and charts only for now: the bot, signals and orders stay crypto and keep running.

Backend
- New `ctb/market/india.py`: fixed list of about 25 NSE large caps (RELIANCE, TCS, HDFCBANK, INFY, ICICIBANK, ...) plus indices NIFTY 50 (`^NSEI`) and SENSEX (`^BSESN`). Data from Yahoo's public chart endpoint `https://query1.finance.yahoo.com/v8/finance/chart/{ticker}` (`.NS` suffix; no key). Symbol must be in the fixed list (no user text reaches the URL), `allow_redirects=False`, timeouts, 2 MiB response cap, 60 s cache, one failure never breaks the others.
- `GET /api/in/quotes` -> `[{symbol,name,last,prev_close,change_pct,ts}]`; `GET /api/in/candles?symbol=&tf=` (tf one of 5, 15, 60, D) -> candle list in the same shape the existing chart expects. Use the existing `_int_q`-style bounds. Market-closed is a normal state: return last known data and a `market_state` field.
- Add `query1.finance.yahoo.com` to the host baseline test.

Frontend
- `lib/store.ts`: `market: "crypto" | "india"`, persisted in `localStorage` inside try/catch.
- `components/TopBar.tsx`: compact segmented button in the header ("Crypto | India"), next to the key button.
- New `components/India.tsx`: watchlist table (symbol, name, last in ₹, change %, colour up/down), click a row to show a candle chart (reuse the existing chart component if it fits; otherwise a small SVG/canvas one). Notice line: "Indian stocks: prices only, delayed up to 15 min. Trading stays on crypto demo." Show ₹ with `en-IN` formatting. Empty/error state shows a message, never crashes.
- In India mode hide nothing destructive: "Stop all" stays visible.

## Test rules
- Opus test-writer: `tests/test_llm_client.py`, `tests/test_india.py` (mock HTTP; edge cases: fenced JSON, wrong types, probabilities not summing to 1, 401/429/5xx, redirect refused, unknown provider, empty key, key never in logs/URL, unknown India symbol, market closed, malformed Yahoo reply, oversize body).
- Haiku runs `pytest` plus `npm run build` and `tsc --noEmit` in `web-next`. Failures go back to a fix plan.
