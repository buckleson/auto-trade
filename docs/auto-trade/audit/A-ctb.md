# Audit A: ctb Python (network, secrets, steering)

Scope: `ctb/`, `scripts/*.py`, `requirements.txt`, `.env.example`, `tests/`. Static only, nothing executed. Date 2026-11-28. Auditor: Audit-A.
Repo files treated as untrusted data. Plan rg patterns A1-A13 were run; every module that makes network calls or touches keys was read in full (`broker/venue.py`, `broker/bybit_rest.py`, `broker/bybit_private_ws.py`, `models.py`, `kairos/client.py`, `kairos/news.py`, `kairos/questions.py`, `universe.py`, `market/context.py`, `engine.py`, `config.py` 1-135 and key loaders, `server.py` middleware/keys/restart/ws/main, `features.build_state`, scripts).

## Summary

| Severity | Count |
|---|---|
| Critical | 0 |
| High | 0 |
| Medium | 2 |
| Low | 4 |
| Info | 5 |

No exfiltration, hidden hosts, telemetry, obfuscation, dynamic code, referral/fee routing, or coin steering found.

## Findings

### A-1: Model API key is sent to a user/env-settable base URL with no host allowlist
- Severity: Medium
- Location: `ctb/engine.py:169-189`, `ctb/models.py:37-39`, `ctb/config.py:153`, `ctb/server.py:526-535`, `ctb/kairos/client.py:189,215`
- Evidence: `if not base_url.startswith("https://"): raise ValueError(...)` then `updates["KAIROS_BASE_URL"] = base_url`; the client builds `url = (base_url or spec.base_url).rstrip("/") + "/v1/systemone"` and sends `Authorization: Bearer {key}`. `POST /api/keys/kairos` takes `body.get("base_url")` and immediately calls `test_model` (sends the key). `KAIROS_BASE_URL` / `TYPESAFE_BASE_URL` read from env/.env have no validation at all (http:// accepted).
- What it does: Any https host can be configured as the model endpoint and will receive the key plus full market state on every decision. Env/.env values skip even the https check.
- Why it matters: Whoever can write the local .env or reach the API (see A-2) can redirect the key to an attacker host. Not triggered by the repo itself; default is `https://minara.cloud` / `https://api.typesafe.ai`.
- Malicious? No. Documented feature (UI shows base_url); no hard-coded redirect.
- Recommendation: Allowlist hosts (minara.cloud, api.typesafe.ai) or require an explicit confirmation flag; apply https check to env-loaded values and to the Jev URL.
- Verified by: Audit-A on 2026-11-28; static only

### A-2: Local control API has no authentication; dev CORS grants write access to localhost:3000
- Severity: Medium
- Location: `ctb/server.py:44-90`, `server.py:788` (host default), `ctb/config.py:251`
- Evidence: `DEV_ORIGINS = {"localhost:3000","127.0.0.1:3000"}`; `dev_cors` sets `Access-Control-Allow-Origin` for them with `POST` allowed; `same_origin_only` only checks Host header, Origin (when present) and `Content-Type: application/json`. No token/session. `CTB_ALLOW_ANY_HOST=1` disables the Host check; `CTB_HOST` can bind non-loopback.
- What it does: Any local process (no Origin header needed) or any page served on :3000 can POST `/api/keys/*`, `/api/trading`, `/api/config`, `/api/kill`-style routes. Defaults bind 127.0.0.1 and Host/Origin checks stop DNS rebinding and ordinary cross-site pages.
- Why it matters: Combined with A-1, a co-resident process can swap keys, change base URL, enable trading (demo funds only). Risk is local-only unless the owner exposes the port.
- Malicious? No. Reasonable local-tool design with a stated threat model.
- Recommendation: Add a per-launch bearer/CSRF token (the desktop app can inject it); drop DEV_ORIGINS from release builds.
- Verified by: Audit-A on 2026-11-28; static only

### A-3: Untrusted RSS text is forwarded to third-party models; XML parsed with stdlib expat
- Severity: Low
- Location: `ctb/market/context.py:68,101-112`, `ctb/features.py:346-355`, `ctb/engine.py:441-453`
- Evidence: `root = ET.fromstring(xml.encode(...))` over CoinDesk/Cointelegraph/Decrypt bodies; headline `title[:160]` goes into `state["recent_headlines"]`, `title + summary[:400]` into the news_return request.
- What it does: External headline text reaches the model prompt (prompt-injection surface) and entity-expansion XML is not hardened.
- Why it matters: A compromised feed could nudge model probabilities. Impact bounded: output is parsed as typed probabilities (`parse.py`/`news.validate`) and still passes local policy gates, calibration and risk caps; no remote response can enable trading. Symbol targets only come from the configured list.
- Malicious? No.
- Recommendation: Accept, or use defusedxml and strip/limit headline text.
- Verified by: Audit-A on 2026-11-28; static only

### A-4: Unpinned Python deps; test tool in runtime requirements
- Severity: Low
- Location: `requirements.txt:1-2`
- Evidence: `aiohttp>=3.10` and `pytest>=8` (sha256 of file `5f04477f...6f447`).
- What it does: Floating versions, no hashes. Names are correct (no typosquats).
- Why it matters: Supply-chain drift for a key-handling app (also affects desktop PyInstaller build, part B).
- Malicious? No.
- Recommendation: Pin with hashes (`pip-compile --generate-hashes`), move pytest to dev requirements.
- Verified by: Audit-A on 2026-11-28; static only

### A-5: Secret storage hygiene
- Severity: Low
- Location: `ctb/config.py:20-33,74-95,98-100`, `ctb/server.py:496-505`
- Evidence: `tmp.write_text(...)` then `os.chmod(tmp, 0o600)` (permissions applied after content is written); `_init_home` returns early when `HOME == ROOT`; `key_hint` returns last 4 chars; keys also live in `os.environ` and are passed through `os.execve` env.
- What it does: Keys stored plaintext in `.env` (0600 after first save). Brief window where the temp file holds secrets with umask perms; a hand-made project-root `.env` keeps its own perms. Last-4 hint shown to browser; full values never returned or logged (confirmed: no log/emit/db.event call includes key material; `features.build_state` sends no equity/account/uid).
- Why it matters: Minor local exposure only.
- Malicious? No.
- Recommendation: Create the temp file with `os.open(..., 0o600)`; consider OS keychain.
- Verified by: Audit-A on 2026-11-28; static only

### A-6: `.env.example` default symbols differ from code default and include non-core assets
- Severity: Low
- Location: `.env.example:38` vs `ctb/config.py:145`
- Evidence: `CTB_SYMBOLS=BTCUSDT,ETHUSDT,HYPEUSDT,XRPUSDT,SOXLUSDT,SOLUSDT,XAUUSDT` (code default `BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,DOGEUSDT`).
- What it does: A copied example selects HYPE, SOXL (stock perp), XAU. Symbols are validated against Bybit listings (`universe.validate`); nothing in prompts, questions or policy favours any asset; `SYMBOL_KEYWORDS` only maps headlines to coins; `LARGE_TRADE_USD` is BTC/ETH thresholds only.
- Why it matters: Looks like a leftover from the author's "Run 3" setup, not steering; users copying the file inherit it.
- Malicious? No (no evidence of promotion).
- Recommendation: Align example with code default or comment it as an example.
- Verified by: Audit-A on 2026-11-28; static only

### A-7: Outbound host inventory matches the baseline
- Severity: Info
- Location: see list
- Evidence: Hosts in code: `api.bybit.com`, `api-demo.bybit.com`, `api-testnet.bybit.com`, `stream.bybit.com`, `stream-demo.bybit.com`, `stream-testnet.bybit.com` (`broker/venue.py`, `market/*`, `universe.py`, `evaluation/labeler.py`); `minara.cloud`, `api.typesafe.ai` (`models.py`); `api.alternative.me`, `query1.finance.yahoo.com`, `www.coindesk.com`, `cointelegraph.com`, `decrypt.co` (`market/context.py`). Non-fetched UI link strings: `console.typesafe.ai/keys`, `testnet.bybit.com`, `www.bybit.com` (`models.py:65`, `venue.py:40,46`). No runtime-built hosts beyond `base_url` (A-1). `scripts/*` use the same clients. Telemetry/analytics: none.
- What it does: n/a
- Why it matters: n/a
- Malicious? No
- Recommendation: Accept. `console.typesafe.ai` is a UI hint link only, not in the baseline list.
- Verified by: Audit-A on 2026-11-28; static only

### A-8: No obfuscation, dynamic code, or process execution
- Severity: Info
- Location: `ctb/server.py:377-387`
- Evidence: A6 rg hits are only `reexec` (a function name) and a regex `re.compile` in `features.py:515`; no `eval/exec/__import__/importlib/marshal/pickle/base64/zlib`; no lines over 300 chars in `ctb`; the only OS exec is `os.execve(sys.executable, [sys.executable, "-m", "ctb.server"] or [sys.executable], env)` with env = current environ plus three fixed overrides. No `subprocess`.
- Malicious? No
- Recommendation: Accept.
- Verified by: Audit-A on 2026-11-28; static only

### A-9: No referral, broker, or fee routing on orders
- Severity: Info
- Location: `ctb/broker/bybit_rest.py:222-285`, `ctb/broker/executor.py:327,520,739`
- Evidence: Order params are `category, symbol, side, orderType, qty, positionIdx, orderLinkId, reduceOnly, timeInForce, price, TP/SL fields`. `orderLinkId` is `ctb-<id>-<uuid8>` (random). No `X-Referer`, brokerId, or affiliate fields; headers are only `X-BAPI-*`.
- Malicious? No
- Recommendation: Accept.
- Verified by: Audit-A on 2026-11-28; static only

### A-10: Venue safety: signed requests never go to mainnet private; no remote switch
- Severity: Info
- Location: `ctb/broker/venue.py:35-50`, `ctb/broker/bybit_rest.py:36-45`, `ctb/broker/bybit_private_ws.py:33`
- Evidence: Only `testnet` and `demo` venues exist; `PRIVATE_HOSTS` = testnet and demo REST hosts; `api.bybit.com` is used only for unsigned `_public` GETs (tests assert it is not in `PRIVATE_HOSTS`). Private WS uses `stream-testnet` / `stream-demo`. Note the `PRIVATE_HOSTS` check in `BybitClient.__init__` is tautological (derived from the same dict); the real control is the closed `VENUES` table. Exploration mode, probe rate and gates are local settings only; model responses are parsed as typed answers and cannot toggle trading.
- Malicious? No
- Recommendation: Accept; optionally hard-code the allowlist literals so a venue edit trips a test.
- Verified by: Audit-A on 2026-11-28; static only

### A-11: What is sent to model vendors
- Severity: Info
- Location: `ctb/features.py:236-360`, `ctb/kairos/client.py:207-215`
- Evidence: Body is `{"model","state","questions"[,"task_profile"]}`; state has market data, derived features, up to 3 headlines, and for open positions `side, entry_price, unrealized_pnl_usd, minutes_open`. No keys, equity, balances, account ids. Trading intent and position PnL are visible to Minara/TypeSafe (inherent to design).
- Malicious? No
- Recommendation: Accept; document in README privacy note.
- Verified by: Audit-A on 2026-11-28; static only

## Close-out

Items checked: A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12, A13.
Items with no finding beyond Info: A1, A2, A6, A7, A8, A10, A11 (see A-7 to A-11).
Findings by item: A5 -> A-1; A12 -> A-2; A13 -> A-4; A3/A4 -> A-5; A9 -> A-6; A9/news -> A-3.
Left out of scope: `ctb/db.py`, `analytics.py`, `quant.py`, `indicators.py`, `calibration.py`, `evaluation/metrics.py`/`validation.py`, `broker/realism.py` were scanned only via rg patterns (no network, key, or exec hits), not read line by line. `kairos_report.md` write (`server.py:276`) contains only public settings. Desktop/web/CI/history are other partitions.

## Verdict

No malicious behaviour found in the ctb Python scope. Network egress is limited to the expected hosts, keys flow only to Bybit (demo/testnet) and the configured model endpoint, and there is no obfuscation, dynamic execution, telemetry, referral routing or coin steering. Two Medium weaknesses (user-settable key-receiving base URL, unauthenticated local API) should be fixed or accepted before release; nothing blocks goals 3 and 5 on its own.
