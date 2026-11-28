# auto trade: TODO

Roles: **Opus-plan** (planner), **Sonnet-dev** (implements), **Opus-test** (writes tests), **Haiku-run** (runs tests, reports). Loop per ADR-001. A failure produces `<ID>-FIX-n` from Opus-plan, and that fix must pass before the next task starts.
Status: `TODO` · `BLOCKED` · `DONE`. Goals run in order: G1 → G2 → G3 → G5. G4 stays BLOCKED until the owner says so.

> **OWNER REMINDER:** the MCP server (G4) has not started and needs your go-ahead. Say "start MCP" to unblock it.

---

## G1: Public repo `buckleson/auto-trade` with CI

| ID | Title | Role | Files | Description | Acceptance | Deps |
|---|---|---|---|---|---|---|
| G1-1 | Create repo, Actions off | Sonnet-dev | none (gh only) | `gh repo create buckleson/auto-trade --public --description "auto trade"`; then `gh api -X PUT repos/buckleson/auto-trade/actions/permissions -F enabled=false` **before** pushing | `gh api repos/buckleson/auto-trade` shows `visibility: public`; `actions/permissions` shows `enabled: false` | none |
| G1-2 | Push full history | Sonnet-dev | git remotes | `git remote rename origin upstream`; `git remote add origin https://github.com/buckleson/auto-trade.git`; `git push origin master --tags`. Do not rewrite history | Remote `master` SHA = local `34be114`+; tags v0.1.0/v0.2.0 present; LICENSE unchanged (`git diff upstream/master -- LICENSE` empty) | G1-1 |
| G1-3 | Neutralise upstream workflows | Sonnet-dev | `.github/workflows/site.yml`, `.github/workflows/desktop.yml` | Delete `site.yml` (Pages for the upstream site). In `desktop.yml`: remove the `push: tags` trigger (keep `workflow_dispatch`), pin every `uses:` to a full commit SHA with a `# vX` comment, and set the top-level `permissions: contents: read` with `contents: write` on the `release` job only | `rg -n 'uses: .*@v' .github` → 0 hits; no `push:` trigger in desktop.yml; site.yml absent | G1-2 |
| G1-4 | Add CI workflow | Sonnet-dev | `.github/workflows/ci.yml` (new) | On `push` and `pull_request` to `master`: job `python` (ubuntu, setup-python 3.12, `pip install -r requirements.txt`, `python -m pytest -q tests`); job `web` (setup-node 22, `npm ci --prefix web-next`, `npx --prefix web-next tsc --noEmit -p web-next`, `npm run lint --prefix web-next`, `npm run build --prefix web-next`). `permissions: contents: read`, actions SHA-pinned, `concurrency` cancel-in-progress. No secrets | Opus-test reviews the YAML statically and G1-5 checks it; no `secrets.`; no `pull_request_target`; the jobs mirror the commands in HANDOFF.md | G1-3 |
| G1-5 | Test: CI static checks | Opus-test | `tests/test_ci_config.py` (new) | Parse every workflow with a stdlib-only line scan: every `uses:` matches `@[0-9a-f]{40}`; no `pull_request_target`; `ci.yml` has `contents: read`; no workflow triggers on `push: tags` | Tests fail on a reintroduced `@v4` or `pull_request_target` | G1-4 |
| G1-6 | Run + enable Actions | Haiku-run | none | Run `python -m pytest -q tests`. After audit D signs off (G2-6), `gh api -X PUT repos/buckleson/auto-trade/actions/permissions -F enabled=true`; check that the first `ci.yml` run is green via `gh run list` | All tests pass locally; first CI run green | G1-5, G2-6 |

## G2: Security audit (read-only, see AUDIT_PLAN.md)

| ID | Title | Role | Files | Description | Acceptance | Deps |
|---|---|---|---|---|---|---|
| G2-1 | Audit A: ctb Python | Opus or Sonnet (read-only) | `findings/A.md` | Items A1-A13 | Every item ID listed with a finding or "clean"; template followed | G1-2 |
| G2-2 | Audit B: desktop | same | `findings/B.md` | Items B1-B7 | same | G1-2 |
| G2-3 | Audit C: web-next | same | `findings/C.md` | Items C1-C8 | same | G1-2 |
| G2-4 | Audit D: CI/site/history | same | `findings/D.md` | Items D1-D11 | same | G1-2 |
| G2-5 | Merge and gate | Opus-plan | `findings/SUMMARY.md`, this file | Dedupe, set final severity, add one `G2-FIX-*` task per Critical/High, and record owner-accepted items in `findings/ACCEPTED.md` | No open Critical/High without a task or owner acceptance | G2-1..4 |
| G2-6 | Sign off workflows | Opus-plan | `findings/SUMMARY.md` | Confirm that G1-3/G1-4 workflows are clean, so Actions can be enabled | Written sign-off line | G2-5, G1-4 |
| G2-7 | Known pre-findings to triage | Opus-plan | `findings/SUMMARY.md` | Pre-seeded from planning: (a) all trading decisions go to opaque paid third-party APIs (minara.cloud / api.typesafe.ai) with the full market state; (b) the Kairos base URL is user-settable from the UI and receives the Bearer key (`ctb/engine.py:169`); (c) the desktop build pip-installs unpinned `pyinstaller`/`aiohttp` (`desktop/scripts/build-backend.mjs`); (d) `requirements.txt` is unpinned; (e) 103 commits share one timestamp; (f) the default symbols include `HYPEUSDT,SOXLUSDT,XAUUSDT`; (g) `web-next/AGENTS.md` carries agent instructions | Each gets a severity and a decision | G2-5 |
| G2-FIX-pin | Pin Python deps (if accepted as Medium+) | Sonnet-dev | `requirements.txt`, `desktop/scripts/build-backend.mjs` | Exact `==` versions; build script installs from a pinned constraint line | `rg '>=' requirements.txt desktop/scripts/build-backend.mjs` → 0 | G2-5 |

## G3: White-label to "auto trade" (ADR-003)

Gate: G2-5 has no open Critical/High findings.

| ID | Title | Role | Files | Description | Acceptance | Deps |
|---|---|---|---|---|---|---|
| G3-1 | Health handshake id | Sonnet-dev | `ctb/server.py:107` (`/api/health`), `desktop/src/main.js:156` | Change `app: "calibrain-harness"` → `"auto-trade"` on both sides in one commit | `rg -n 'calibrain' ctb/server.py desktop/src desktop/scripts` → 0 (for the id) | gate |
| G3-2 | Desktop metadata | Sonnet-dev | `desktop/package.json`, `desktop/package-lock.json` (root `name` fields only, hand edit), `desktop/src/main.js`, `desktop/src/splash.html` | name `auto-trade`, productName/APP_TITLE `auto trade`, appId `dev.autotrade.app`, artifactName `auto-trade-${os}-${arch}.${ext}`, dmg title, nsis shortcutName, author `auto trade`, the `calibrain://` → `autotrade://` scheme (main.js and splash.html), About text | `rg -i calibrain desktop -g '!package-lock.json'` → 0; lock root name = `auto-trade` | G3-1 |
| G3-3 | Backend strings | Sonnet-dev | `ctb/server.py:31,33,794`, `ctb/engine.py:257`, `ctb/config.py:30`, `ctb/market/context.py:40` UA → `auto-trade/0.1` | Rename user-visible strings only; keep the `ctb` package and the `CTB_*` env vars | `rg -i calibrain ctb` → 0 | G3-1 |
| G3-4 | Web UI | Sonnet-dev | `web-next/package.json` (+lock root), `web-next/app/layout.tsx`, `web-next/components/TopBar.tsx`, `web-next/app/globals.css`, `web-next/app/icon.svg`, `web-next/README.md`, `web-next/scripts/coin-icons.mjs` (UA) | Title, metadata, header wordmark, icon | `rg -i calibrain web-next -g '!*lock.json' -g '!public/**'` → 0 | gate |
| G3-5 | Brand assets | Sonnet-dev | `docs/brand/*` → `docs/brand/auto-trade-{icon,logo-dark,logo-light,mark-dark,mark-light}.svg`; `site/favicon.svg`; `desktop/build/icon.icns` (+ `icon.ico`/`icon.png` if present) | Plain SVG text wordmark "auto trade" plus a simple mark, made by hand with no external tools. Rename the files and update every reference. The `.icns` regeneration is listed as a manual follow-up, because `make-icons.js` needs Electron (not run in this pipeline) | `rg -i calibrain docs/brand site` → 0; no broken refs (`rg -o 'docs/brand/[^")]+' -r` files exist) | G3-4 |
| G3-6 | Media + site + README | Sonnet-dev | `docs/media/calibrain-harness-*` → `docs/media/auto-trade-*`, `site/index.html`, `README.md`, `.env.example` (comments) | Rename media files (`git mv`); site OG URLs → `buckleson.github.io/auto-trade`, REPO const → `buckleson/auto-trade`; README badges/links → buckleson; add the attribution line "auto trade is derived from calibrain-harness by zadescoxp (MIT)" | Final grep from ADR-003 shows only the attribution line and LICENSE | G3-5 |
| G3-7 | Tests for white-label | Opus-test | `tests/test_branding.py` (new) | (1) repo-wide stdlib walk: no `calibrain`/`zadescoxp` outside LICENSE, the README attribution line, `docs/auto-trade/`, lockfiles, and `web-next/public/`; (2) LICENSE sha256 equals the pre-change value (record it in the test); (3) `/api/health` handler id == `desktop/src/main.js` expected id (string-compare both files); (4) edge: there is no file name containing `calibrain` | All pass; flipping any one string fails a test | G3-6 |
| G3-8 | Run | Haiku-run | none | `python -m pytest -q tests`; `npx --prefix web-next tsc --noEmit -p web-next` | Green | G3-7 |

## G5: Remove app/terminal authentication (ADR-004)

| ID | Title | Role | Files | Description | Acceptance | Deps |
|---|---|---|---|---|---|---|
| G5-0 | Confirm scope with owner | Opus-plan | none | Static review found **no** app login and **no** terminal login. Ask the owner which login is meant (hosted deployment? another branch?). Keep the Host/Origin checks | Owner answer recorded here | G3-8 |
| G5-1 | Regression test: no credential gate | Opus-test | `tests/test_no_auth.py` (new) | Using `aiohttp.test_utils.TestServer`/`TestClient` inside `asyncio.run` on `ctb.server.make_app(<stub engine>)`. `tests/test_server_host.py` only unit-tests `_allowed_host`, so build a minimal engine stub or test the middleware `same_origin_only` directly: every GET `/api/*` with `Host: 127.0.0.1` returns non-401/403 with no credentials; edge: `Host: evil.com` still returns 421; a cross-origin `Origin` on a POST still returns 403; `/ws` with a foreign Origin is refused | Tests pass on the current code | G5-0 |
| G5-2 | Remove the identified login (only if G5-0 names one) | Sonnet-dev | TBD from G5-0 | Remove only that login. Do not touch `/api/keys/*`, Bybit signing, or `.env` key storage | G5-1 still green; new test for the removed gate | G5-0 |
| G5-3 | Run | Haiku-run | none | `python -m pytest -q tests` | Green | G5-1/2 |

## G4: Provider-agnostic MCP server: **BLOCKED (owner trigger required)**

> **REMINDER TO OWNER:** G4 is planned but parked. Say "start MCP" to unblock it.

| ID | Title | Role | Files | Description | Acceptance | Deps | Status |
|---|---|---|---|---|---|---|---|
| G4-1 | Pin `mcp` dependency | Sonnet-dev | `requirements.txt` | Add `mcp==<exact version>` after the owner OKs a new dependency | pinned | owner | BLOCKED |
| G4-2 | Read-only MCP server | Sonnet-dev | `ctb/mcp_server.py` (new) | stdio server, a thin client of `http://127.0.0.1:${CTB_PORT}`; tools: get_overview, get_market, get_decisions, get_trades, get_metrics, get_validation, get_news. No LLM keys held | Tools listed; each maps to one GET | G4-1 | BLOCKED |
| G4-3 | Guarded write tools | Sonnet-dev | `ctb/mcp_server.py` | set_trading/close_position/kill registered only when `AUTO_TRADE_MCP_ALLOW_WRITE=1` | Without the flag, the tools are absent | G4-2 | BLOCKED |
| G4-4 | `llm` provider adapter | Sonnet-dev | `ctb/models.py`, `ctb/llm/client.py` (new), `ctb/config.py`, `.env.example` | Two transports: OpenAI-compatible chat + JSON schema (OpenAI, Mistral, Gemini-openai, generic) and Anthropic Messages. Env `CTB_LLM_PROTOCOL/BASE_URL/MODEL/API_KEY`; https-only except localhost; output goes through `kairos/parse.validate` | Adapter returns validated answers or raises ModelError | G4-1 | BLOCKED |
| G4-5 | Key UI for llm provider | Sonnet-dev | `ctb/server.py` (`/api/keys/llm`), `web-next/components/Modals.tsx` | Same pattern as `/api/keys/jev`; `key_hint` only | Key never returned in full | G4-4 | BLOCKED |
| G4-6 | Tests | Opus-test | `tests/test_mcp.py`, `tests/test_llm_adapter.py` | Mocked HTTP (no network): each protocol's request shape; malformed JSON → error, not a signal; http:// non-local URL rejected; write tools hidden by default; key absent from logs/responses | All pass | G4-2..5 | BLOCKED |
| G4-7 | Run | Haiku-run | none | `python -m pytest -q tests` | Green | G4-6 | BLOCKED |

## G2b: security fixes (from audit A-D, see FIXES.md)

The full spec for each task (files and lines, change, acceptance, test edge cases, break risk) is in `FIXES.md`. Each task has its own PR. Opus-test writes `tests/test_fix_<id>.py`. Haiku-run runs the full suite after each merge. Tasks within a batch touch disjoint files and may run in parallel (an explicit exception to ADR-001). A batch must be DONE before the next starts. G2b-FIX-pin replaces G2-FIX-pin (now F-04 + F-12). Host/Origin guards stay (A-2 decision in FIXES.md, binding on G5).

| ID | Finding | Role | Files | Batch | Status |
|---|---|---|---|---|---|
| F-01 | A-1, C4-2 model base_url https + allowlist, no redirects | Sonnet-dev | ctb/models.py, ctb/engine.py, ctb/config.py, ctb/kairos/client.py | 1 | TODO |
| F-02 | A-2 dev CORS behind CTB_DEV_CORS=1 | Sonnet-dev | ctb/server.py, .env.example | 1 | TODO |
| F-03 | A-3 RSS DTD/size guard, strip control chars | Sonnet-dev | ctb/market/context.py | 1 | TODO |
| F-04 | A-4, C6-3, D2-2 exact-pin requirements.txt | Sonnet-dev | requirements.txt | 1 | TODO |
| F-07 | A gap: read-only review of the unread modules | Sonnet-dev (read-only) | docs/auto-trade/audit/A-ctb-addendum.md | 1 | TODO |
| F-09 | B2-2 DevTools dev-only, permission check, will-redirect | Sonnet-dev | desktop/src/main.js | 1 | TODO |
| F-14 | C4-3 safeKeysUrl for keys_url hrefs | Sonnet-dev | web-next/lib/safe-url.ts (new), components/Modals.tsx, lib/store.ts | 1 | TODO |
| F-16 | C7-1 delete web-next/AGENTS.md | Sonnet-dev | web-next/AGENTS.md | 1 | TODO |
| F-18 | D10-1, A-11 README privacy note | Sonnet-dev | README.md | 1 | TODO |
| F-17 | D1-1, D2-1 per-job permissions + SHA pins | Sonnet-dev | (amends G1-3 acceptance; G1-5 tests extended) | with G1-3 | TODO |
| F-05 | A-5 os.open O_EXCL 0o600 for .env writes | Sonnet-dev | ctb/config.py | 2 | TODO |
| F-06 | A-6 .env.example symbols = code default | Sonnet-dev | .env.example | 2 | TODO |
| F-08 | B2-2 CSP + nosniff on UI responses | Sonnet-dev | ctb/server.py | 2 | TODO |
| F-10 | B3-1 backend env allowlist (Windows risk) | Sonnet-dev | desktop/src/main.js | 2 | TODO |
| F-12 | B4-1 pin pip/pyinstaller in build script | Sonnet-dev | desktop/scripts/build-backend.mjs | 2 | BLOCKED (owner: PyInstaller version) |
| F-15 | C6-1 exact-pin web-next direct deps | Sonnet-dev | web-next/package.json, package-lock.json (root) | 2 | TODO |
| F-11 | B3-2 chmod log dir/file | Sonnet-dev | desktop/src/main.js | 3 | TODO |
| F-13 | B5-1 drop allow-unsigned-executable-memory; keep + document disable-library-validation | Sonnet-dev | desktop/build/entitlements.mac.plist | 3 | TODO (owner macOS build check before merge) |

Accepted without code: B3-3 (A-2 rationale), D6-1, D9-1. Owner must verify packaged builds for F-09, F-10, F-12 and F-13.
