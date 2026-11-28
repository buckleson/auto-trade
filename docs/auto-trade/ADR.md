# auto trade: Architecture Decision Records

Status date: 2026-11-28. Planner: Opus. Source: `zadescoxp/calibrain-harness` @ `34be114` (v0.2.0), MIT.
Everything below comes from static reading only. No repo code was run.

## Repo snapshot (as found)

| Area | Path | Notes |
|---|---|---|
| Backend (Python 3.12, aiohttp) | `ctb/` (~8.5k LOC) | Entry `python -m ctb.server` (`ctb/server.py:main`, binds 127.0.0.1:8800). Engine `ctb/engine.py`. Config/.env I/O `ctb/config.py` (`save_env`, chmod 0o600). |
| Model clients (outbound) | `ctb/models.py`, `ctb/kairos/client.py` | "System One" API: `POST {base}/v1/systemone`, Bearer key. Kairos at `https://minara.cloud` (DMind/Minara), Jev at `https://api.typesafe.ai` (TypeSafe). Base URL can be overridden from the UI (`POST /api/keys/kairos`, `ctb/engine.py:169`). |
| Exchange (outbound) | `ctb/broker/{bybit_rest,bybit_private_ws,venue,executor}.py`, `ctb/market/{bybit_public,testnet_ws}.py` | Bybit demo/testnet signed REST + private WS; mainnet public data. |
| Other data (outbound) | `ctb/market/context.py` | coindesk/cointelegraph/decrypt RSS, `api.alternative.me`, `query1.finance.yahoo.com`. UA string `classifier-trading-bot/0.1`. |
| Local HTTP API | `ctb/server.py` | ~35 routes under `/api/*`, `/stream` (SSE), `/ws`. No authentication. Host-header and Origin checks (`_allowed_host`, `same_origin_only`, lines 44-90) block DNS rebinding and cross-origin calls. |
| Web UI | `web-next/` (Next 16.4.6, React 19.3, static export `out/`) | `lib/api.ts` calls the same origin only. Key entry dialogs in `components/Modals.tsx`. 820 generated logos in `public/`. |
| Desktop | `desktop/` (Electron 45.4.1, electron-builder 26.18.0) | `src/main.js` spawns the frozen backend (PyInstaller via `scripts/build-backend.mjs`). No auto-updater found. `afterPack` hook `scripts/adhoc-sign.js` runs `codesign`. |
| CI | `.github/workflows/desktop.yml` (tags `v*`, `contents: write`, publishes release), `site.yml` (Pages deploy on push to `master` touching `site/**`) | No PR/push test workflow exists. |
| Tests | `tests/` (pytest, 71 tests, offline; `conftest.py` sets `CTB_ENV_FILE=/dev/null`) | |
| Brand | `docs/brand/*.svg`, `site/`, `web-next/app/icon.svg`, `desktop/build/icon.*`, `docs/media/*` | "Calibrain Harness" appears in about 46 files. |

---

## ADR-001: Delivery pipeline and roles

**Context.** The code has unknown provenance and handles exchange API keys. Work must be repeatable, reviewable and cheap to redo.

**Decision.** Every task goes through one fixed loop:
1. **Opus (planner)** writes or updates `TODO.md` tasks: exact files, acceptance criteria, dependencies.
2. **Sonnet-dev** implements a single task on a branch `at/<TASK-ID>`. It changes only the listed files and opens a PR.
3. **Opus-test** (a second Opus, which never sees the dev's reasoning) writes tests from the acceptance criteria, including edge cases, in `tests/` (pytest) or `web-next` (`tsc --noEmit` and lint checks).
4. **Haiku-run** runs the commands in `HANDOFF.md#running-tests` exactly as written and reports pass/fail with logs. It does not edit anything.
5. On a failure, the log goes back to **Opus (planner)**, which writes a fix task `<TASK-ID>-FIX-n`. That fix must pass before the next task starts.
Tasks run in series by default. Only the read-only audit partitions (AUDIT_PLAN.md) run in parallel.

**Consequences.** Throughput is slower, but every change has a test and a planner decision behind it. The role boundaries keep the developer from also grading its own work. Haiku cannot fix tests, so a flaky test also comes back to Opus.

## ADR-002: Audit-first gate

**Context.** Goal order is: repo plus CI first, audit second, then changes. Some upstream workflows fire as soon as code is pushed (`site.yml` deploys GitHub Pages on any push to `master` touching `site/**`), and `desktop.yml` holds `contents: write`. History looks synthetic: 103 of 297 commits share the timestamp `2026-11-10 19:17:13 +0530`. There is one author (`zadescoxp`) plus one external PR (#1, LavX, local hardening).

**Decision.**
- Create `buckleson/auto-trade` with **Actions disabled** (`gh api -X PUT repos/buckleson/auto-trade/actions/permissions -F enabled=false`) **before** the first push. Push the full history so provenance stays auditable.
- Run the audit (AUDIT_PLAN.md, partitions A-D in parallel, read-only).
- While the audit runs, add `ci.yml` (tests only, `permissions: contents: read`, actions pinned to SHAs). Delete or neutralise `site.yml` and set `desktop.yml` to `workflow_dispatch` only. Re-enable Actions only after audit partition D signs off.
- **Gate:** white-label (goal 3) and auth work (goal 5) cannot start while any finding is Critical or High. Each such finding must be fixed (with its own TODO task) or explicitly accepted by the owner in `docs/auto-trade/findings/ACCEPTED.md`.

**Consequences.** The public repo briefly hosts unaudited code. The upstream is already public, so this exposure is small. No workflow runs with write tokens before review.

## ADR-003: White-label approach

**Context.** The brand appears in user-visible strings, package metadata, the Electron `appId`/`productName`/artifact names, the health handshake (`/api/health` returns `app: "calibrain-harness"`, which `desktop/src/main.js:156` checks), the `calibrain://` splash scheme (`main.js:270`), site and OG URLs (`zadescoxp.github.io`), README badges, SVG logos, and media file names (`docs/media/calibrain-harness-*`).

**Decision.**
- Display name **"auto trade"**, slug **`auto-trade`**, appId **`dev.autotrade.app`**, URL scheme **`autotrade://`**, repo URLs `github.com/buckleson/auto-trade`.
- Rename all user-facing and package-metadata identifiers: `desktop/package.json` (name, productName, author, appId, artifactName, dmg title, nsis shortcutName), `web-next/package.json` name, the health `app` id on **both** sides in one task, window and about titles, the server banner, site meta, README, and the logo/media file names along with every reference to them.
- **Keep** the Python import package `ctb` and the `CTB_*` env prefix. They are internal, not branding, and renaming them would touch every import, test, the PyInstaller spec and users' `.env` for no user-visible gain (YAGNI). Revisit only if the owner asks.
- **Keep** `LICENSE` byte for byte, including `Copyright (c) 2026 zadescoxp and Calibrain Harness contributors`. Add a NOTICE line to README: "auto trade is derived from calibrain-harness (MIT)".
- New logos are simple SVG placeholders generated in-repo (no external design service). Third-party coin and venue logos in `web-next/public/` are not ours to rebrand and stay as they are.
- Done when `rg -i 'calibrain|zadescoxp' -g '!LICENSE' -g '!docs/auto-trade/**' -g '!*lock.json'` returns only the README attribution line.

**Consequences.** Existing desktop users' data path changes, because Electron `userData` follows productName. That is acceptable for a fresh fork. Lockfiles need regenerating only for the root `name` field, which the dev edits by hand without any `npm install`.

## ADR-004: Authentication removal scope

**Context.** The static read found **no app login and no terminal login**. There are no login, session, cookie, password or token routes in `ctb/server.py`, no gate in `web-next/components/Terminal.tsx` or `TopBar.tsx`, and no auth in `desktop/src/main.js`. The only auth code is outbound: Bybit HMAC signing (`ctb/broker/bybit_rest.py:96-100`), Bybit private WS `op: auth` (`bybit_private_ws.py:46-59`), and the model Bearer key (`ctb/kairos/client.py:141`). All of these are out of scope (venue and API-key handling). The server's Host/Origin checks are **anti-DNS-rebinding protection, not a login**.

**Decision.**
- Goal 5 starts as a **verification task** (TODO G5-1): Opus-test writes a test asserting that every `/api/*` GET answers 200 with a local Host and no credentials. If the owner points at a specific login surface we missed (for example a hosted deployment or an upstream branch), a new task is planned for it.
- **Do not remove** `_allowed_host` / `same_origin_only` / the websocket Origin check, or the `127.0.0.1` default bind. Removing them would let any website the user visits drive trades and swap keys through the browser.
- Do not touch `/api/keys/*`, `.env` handling, or exchange signing.

**Consequences.** Goal 5 may end as "nothing to remove" plus a regression test. This needs owner confirmation (TODO G5-0).

## ADR-005: Provider-agnostic MCP server (BLOCKED until the owner triggers it)

**Context.** Today's "models" are not chat LLMs. They are two proprietary "System One" classifier APIs (`ctb/models.py` `MODELS`) that receive the market state plus up to 8 questions and return typed answers. The owner wants an MCP server usable with any LLM key: Anthropic, OpenAI/Codex, Gemini, Mistral, or a generic OpenAI-compatible endpoint.

**Decision (design only).**
- **Two layers, smallest first:**
  1. `ctb/mcp_server.py`: an MCP server over stdio (official `mcp` Python SDK, pinned) that is a thin client of the **local** API at `127.0.0.1:<port>`. Tools: `get_overview`, `get_market(symbol)`, `get_decisions(limit)`, `get_trades`, `get_metrics`, `get_validation`, `get_news`. Write tools (`set_trading`, `close_position`, `kill`) are present only with `AUTO_TRADE_MCP_ALLOW_WRITE=1`, and venues stay demo/testnet only. MCP is client-side LLM agnostic by nature: the user's MCP client (Claude Code, Codex CLI, Gemini CLI, any MCP host) brings its own key. The server holds **no LLM keys**.
  2. Optional `llm` provider in `ctb/models.py`, so the harness itself can ask a general LLM the existing questions. One adapter interface `ask(state, questions) -> answers` with exactly two transports: **OpenAI-compatible Chat Completions with JSON-schema output** (covers OpenAI, Mistral `https://api.mistral.ai/v1`, Gemini `https://generativelanguage.googleapis.com/v1beta/openai/`, and any generic base URL) and **Anthropic Messages** (native). Settings: `CTB_LLM_PROTOCOL=openai|anthropic`, `CTB_LLM_BASE_URL`, `CTB_LLM_MODEL`, `CTB_LLM_API_KEY`. These are stored in `.env` via `save_env` (0600) and never returned by `/api/keys` beyond `key_hint`.
- Base URLs must be `https://` (same rule as `engine.py:173`), except `http://127.0.0.1`/`localhost` for local servers.
- Answers go through the existing `ctb/kairos/parse.py:validate`. Invalid output counts as an ERROR, never a trade signal.

**Consequences.** No vendor SDKs are needed (aiohttp only), only one new dependency (`mcp`). The work is blocked behind an explicit owner trigger. **Reminder: the owner must say "start MCP" before tasks G4-* leave BLOCKED.**
