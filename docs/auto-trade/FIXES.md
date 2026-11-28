# auto trade: G2b security fix plan

Planner: Opus. Date 2026-11-28. Source: audit reports `audit/A-ctb.md`, `audit/B-desktop.md`, `audit/C-web-deps.md`, `audit/D-ci-history.md` (static only). No Critical/High findings exist, so G3 is not gated on these. This plan covers every Medium and Low finding, plus the gap A-ctb left (modules it did not read in full).

Line numbers are from `34be114`. Re-check them before editing, because they move as other tasks merge.

## Ground rules (in addition to HANDOFF.md)

- One task per branch `at/<ID>` and one PR per task. Change **only** the files listed for the task.
- The Host/Origin guards (`ctb/server.py` `_allowed_host`, `same_origin_only`, the `/ws` Origin check, the default `127.0.0.1` bind) **must stay**. No task here or in G5 may remove or loosen them.
- **Dependency versions:** take exact versions only from an existing lockfile (`web-next/package-lock.json`, `desktop/package-lock.json`) or from a resolution produced by a sanctioned install (`pip freeze` in the `.venv` Haiku-run builds per HANDOFF "Running tests"). Do not look versions up on, or download from, any site outside the AUDIT_PLAN baseline. Do not add `--extra-index-url`, git, or URL dependencies.
- **No new dependencies** (no defusedxml, no pip-tools). Any task that seems to need one goes back to Opus-plan.
- Opus-test writes `tests/test_fix_<id>.py` (one new file per task, so test files never conflict). Tests are offline: no real sockets to external hosts and fake keys only (`"k"`, `"s"`).
- **Parallel exception to ADR-001:** tasks in the same batch touch disjoint files and may be developed in parallel. Merge them one at a time in ID order, and Haiku-run runs the full suite after each merge. No task from batch N+1 starts until every batch-N task is DONE.

## Disposition of every Medium/Low finding

| Finding | Sev | Disposition |
|---|---|---|
| A-1 key to settable base URL | M | **F-01** |
| A-2 local API no auth, dev CORS | M | **F-02** (minimal option, see below) |
| A-3 RSS into prompts, stdlib XML | L | **F-03** |
| A-4 / C6-3 / D2-2 unpinned Python deps | L/M/M | **F-04** (requirements) + **F-12** (build script); D2-2 is fixed by F-04 because desktop.yml:41 installs `requirements.txt` |
| A-5 secret-file perms ordering | L | **F-05** |
| A-6 `.env.example` symbols | L | **F-06** |
| A gap: db/analytics/quant/indicators/calibration/evaluation metrics+validation/broker realism not read | n/a | **F-07** (read-only review) |
| B2-2 shell hardening (DevTools, permission check, redirects) | L | **F-09** |
| B2-2 CSP for app origin (backend side) | L | **F-08** |
| B3-1 env passthrough | L | **F-10** |
| B3-2 log file/dir perms | L | **F-11** |
| B3-3 predictable port / local API | L | Accept. Covered by the F-02 rationale |
| B4-1 build installs unpinned | M | **F-12** |
| B5-1 broad macOS entitlements | M | **F-13** (owner-verified build required) |
| C4-2 UI base URL | M | Covered by F-01 (server side enforces it; the UI shows the server's 400 error) |
| C4-3 `keys_url` href unchecked | L | **F-14** |
| C6-1 caret ranges web-next | M | **F-15** |
| C7-1 `web-next/AGENTS.md` | L | **F-16** |
| D1-1 workflow `contents: write` / D2-1 tag-pinned actions | M/M | **F-17** = amend G1-3 (no separate PR, since G1-3 owns those files) |
| D6-1 timestamp clustering | L | Accept (history is not rewritten, per G1-2) |
| D9-1 large media blobs | L | Accept (G3-6 renames them; LFS is YAGNI) |
| D10-1 vendor ties / A-11 data to vendor | L/Info | **F-18** README disclosure |

## A-2 decision (local API without auth)

**Recommendation (minimal and safe):** do not add a token or a login. Gate the `next dev` CORS origins behind an explicit dev flag (F-02), keep the Host/Origin/JSON checks exactly as they are, and accept the residual "local process" risk.

Rationale: a same-user local process can already read `.env` (0600 protects against other users, not the same user) and the SQLite DB, so a per-launch token adds little against that threat. It would also add state that Electron, `python -m ctb.server` browser use, and the planned MCP server (G4) would all have to carry. Today's real exposure is a page served on `localhost:3000` (any local dev server) getting CORS write access. F-02 closes that.

**Interaction with G5 (owner asked to remove login):** a token added now would be exactly the kind of "login" G5 would later remove, which is another reason not to add one. G5 must treat `_allowed_host`, `same_origin_only`, the `/ws` Origin check, the 127.0.0.1 default bind, and the new `CTB_DEV_CORS` gate as **DNS-rebinding/CSRF protection, not authentication**. They MUST stay. G5-1 tests already assert this.

---

## Tasks

Every task: Role **Sonnet-dev** (F-07 is a read-only review by Sonnet-dev), tests by **Opus-test**, run by **Haiku-run**.

### F-01: Model base URL: https + host allowlist everywhere (A-1, C4-2)
- **Files:** `ctb/models.py` (add helper; `ModelSpec.base_url` at 37-39), `ctb/engine.py:169-179` (`set_kairos_key`), `ctb/config.py:153` (`kairos_base_url`), `ctb/kairos/client.py:148` (the `session.post`).
- **Change:**
  1. In `ctb/models.py` add `ALLOWED_MODEL_HOSTS = frozenset({"minara.cloud", "api.typesafe.ai"})` and `def check_base_url(url: str) -> str`. The function returns the normalised origin `https://<host>` or raises `ValueError`. It parses with `urllib.parse.urlsplit` after `.strip()` and requires: scheme exactly `https`; `username`/`password` both None (reject any `@`); `port` None or 443; path empty or `/`; no query and no fragment; the hostname is pure ASCII (reject IDN/punycode-lookalikes by allowlisting exact ASCII names only); and `hostname.lower()` with any trailing `.` removed is in the allowlist (exact match, no suffix match).
  2. `engine.set_kairos_key`: replace the `startswith("https://")` check with `check_base_url` and keep the same `ValueError` → HTTP 400 path (`server.py:534-537` is unchanged).
  3. Env/.env values: `ModelSpec.base_url` (covers `KAIROS_BASE_URL` and `TYPESAFE_BASE_URL`, i.e. the Jev URL) and `config.py:153` run the raw value through `check_base_url`. If it is invalid, **fall back to the spec default** and print one warning line naming the variable but not its value (never raise at import, because a bad `.env` must not brick desktop start-up).
  4. `client.py`: pass `allow_redirects=False` to `self.session.post(...)`. A 3xx then surfaces as a non-200 error through `_error_from`, so the Bearer key is never replayed to a redirect target.
- **Acceptance:** `rg -n 'startswith\("https://"\)' ctb/engine.py` → 0. Every path that sets a model URL goes through `check_base_url`. The default hosts still work. The API returns 400 for a rejected URL and the key is **not** saved (`save_env` is not called).
- **Behaviour change (flag):** anyone using a custom/proxy model endpoint loses it. Adding a host needs an allowlist edit plus an ADR entry (HANDOFF rule 2). Redirecting endpoints now fail visibly. Verify that `/api/keys` still shows `base_url` and that `test_model("kairos")` is still called with a valid URL.
- **Tests:** `https://minara.cloud`, `https://minara.cloud/`, `HTTPS://MINARA.CLOUD` → ok; `https://api.typesafe.ai` ok. Reject: `http://minara.cloud`; `https://good@evil.com`; `https://minara.cloud@evil.com`; `https://user:pw@minara.cloud`; `https://evil.com/minara.cloud`; `https://minara.cloud.evil.com`; `https://evilminara.cloud`; `https://minara.cloud:8443`; `https://minara.cloud/v1`; `https://minara.cloud?x=1`; `https://minara.cloud#f`; IDN/lookalike `https://mіnara.cloud` (Cyrillic і), `https://xn--mnara-…`; `https://minara.cloud.` (decide: allowed after trailing-dot strip, and assert it normalises); `""`, `"   "`, `None` via API → treated as "no base_url" (keeps current), not crash; `javascript:alert(1)`, `file:///etc/passwd`, `//minara.cloud`; `https://[::1]`, `https://127.0.0.1`. Env override: `KAIROS_BASE_URL=http://evil` and `TYPESAFE_BASE_URL=https://evil.com` → spec default used, warning printed without the value. API: POST `/api/keys/kairos` with a bad base_url → 400 and `.env` (tmp path via `CTB_ENV_FILE`/monkeypatched `ENV_PATH`) unchanged. Redirect: a mocked session receives `allow_redirects=False`, and a mocked 302 → error, no second request.

### F-02: Dev CORS only behind `CTB_DEV_CORS=1` (A-2)
- **Files:** `ctb/server.py:38` (`DEV_ORIGINS`), `server.py:51-53` (`_allowed_origin`), `server.py:60-74` (`dev_cors`), `.env.example` (one commented line).
- **Change:** make a module-level helper `_dev_origins()` return `DEV_ORIGINS` only when `os.environ.get("CTB_DEV_CORS") == "1"`, else an empty set. Use it in both `_allowed_origin` and `dev_cors`. Add `# CTB_DEV_CORS=1   # only while running \`next dev\` on :3000` to `.env.example`. Do **not** touch `_allowed_host`, the Host check, the JSON content-type check, or the `/ws` check.
- **Acceptance:** without the flag, Origin `http://localhost:3000` on a POST → 403 and no ACAO header. With the flag, the current behaviour is unchanged. `git diff` shows no change to `_allowed_host` or the 421/415 branches.
- **Behaviour change (flag):** UI developers using `next dev` must set `CTB_DEV_CORS=1`. Packaged desktop and static builds are unaffected (they are same-origin).
- **Tests:** POST `/api/trading` with Origin `http://localhost:3000` and no flag → 403; OPTIONS from :3000 → no `Access-Control-Allow-Origin`; with flag → ACAO echoes origin; flag value `"true"`/`"0"`/`""` → treated as off; Origin `http://localhost:3000.evil.com` → 403 with the flag on; `Host: evil.com` → 421 (regression); same-origin POST with `Content-Type: text/plain` → 415 (regression); GET with no Origin from 127.0.0.1 → 200.

### F-03: Harden RSS parsing and headline text (A-3)
- **Files:** `ctb/market/context.py` (the `ET.fromstring` call near line 101 and the headline/summary assembly at 101-112).
- **Change:** before `ET.fromstring`, refuse bodies larger than 2 MiB and bodies containing `<!DOCTYPE` or `<!ENTITY` (case-insensitive). The feed is then skipped, as on any parse error. Strip control characters (`\x00-\x1f` except space) from title and summary before the existing `[:160]`/`[:400]` truncation. No new dependency (expat in 3.12 already blocks external entities; refusing DTDs removes entity expansion).
- **Acceptance:** valid RSS still parses to the same items. A DTD-bearing or oversize feed yields no items and no exception escapes.
- **Behaviour change:** a feed that legitimately ships a DOCTYPE is dropped. Verify the three current feeds do not (Opus-test uses fixtures, no network).
- **Tests:** a normal RSS fixture → items; billion-laughs fixture → 0 items, no hang (wrap in a timeout); `<!doctype` lowercase → rejected; external entity `SYSTEM "file:///etc/passwd"` → rejected; 2 MiB + 1 byte → rejected; exactly 2 MiB → parsed; a title containing `\x1b[31m` and `\n` → stripped; a 1000-char title → ≤160 chars; empty body → 0 items.

### F-04: Pin Python requirements exactly (A-4, C6-3, D2-2; supersedes G2-FIX-pin part 1)
- **Files:** `requirements.txt`.
- **Change:** replace `aiohttp>=3.10` / `pytest>=8` with `==` pins for the **full transitive closure**, taken from `pip freeze` in the `.venv` Haiku-run built per HANDOFF (Python 3.12, default index only). Add a header comment saying where the versions came from. Keep pytest in this file: moving it would change the CI/HANDOFF commands, and PyInstaller does not bundle it (F-12 installs runtime deps only). **Hashes:** deferred and documented in the header. Correct per-platform hashes need pypi.org/files.pythonhosted.org added to the AUDIT_PLAN baseline (ADR) or pip-tools (a new dependency). Raise this with the owner; do not fetch them.
- **Acceptance:** `rg -n '>=|~=|<|\*' requirements.txt` → 0; every non-comment line matches `^[A-Za-z0-9_.-]+==[0-9][^ ]*$`; the full suite passes in a fresh venv.
- **Tests:** a line-format test with edge cases: blank lines, comments, `-r` includes rejected, `--index-url`/`--extra-index-url`/`git+`/`http` lines rejected, `aiohttp` and `pytest` present, no duplicate package names (case/`_`-`-` normalised).

### F-05: Create secret files 0600 before writing (A-5)
- **Files:** `ctb/config.py:30-31` (`_init_home` seed write) and `config.py:91-94` (`save_env` tmp write).
- **Change:** for both writes: `tmp.unlink(missing_ok=True)`, then `fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)`, then `with os.fdopen(fd, "w", encoding="utf-8") as f: f.write(...)`, then keep `tmp.replace(path)`. Keep the existing `os.chmod(..., 0o600)` as a belt-and-braces step for pre-existing files (`_init_home` on an existing `.env`). Do not use `os.fchmod` (missing on Windows with Python 3.12). For the seed file, write to `ENV_PATH` via the same O_EXCL pattern.
- **Acceptance:** at no point does a file holding key material exist with mode wider than 0600 (POSIX). Windows behaviour is unchanged. `save_env` semantics (upsert, comments kept, newline validation) are unchanged.
- **Tests (POSIX; skip mode assertions on Windows):** with `os.umask(0)` → resulting `.env` is 0600; a stale `.env.tmp` pre-created with 0644 holding old content → the result is 0600 and does not contain the stale content; patch `os.open` to record its mode arg == 0o600; a write failure mid-way leaves the original `.env` intact; a value with `\n` still raises `ValueError` and creates no tmp; the existing key is updated in place and comments are preserved; a symlink at `.env.tmp` → O_EXCL after unlink does not follow it (it is replaced).

### F-06: Align `.env.example` symbols with the code default (A-6)
- **Files:** `.env.example:37-38`.
- **Change:** `CTB_SYMBOLS=BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,DOGEUSDT` (= `config.py:145`). Change the comment `(Run 3 setup)` to `(same as the built-in default)`.
- **Acceptance:** a test parses both values and asserts they are equal.
- **Tests:** equality with the code default; no `HYPEUSDT|SOXLUSDT|XAUUSDT` in `.env.example`; every symbol matches `^[A-Z0-9]+USDT$`.

### F-07: Read-only review of the modules A-ctb skipped (A gap)
- **Files (read):** `ctb/db.py`, `ctb/analytics.py`, `ctb/quant.py`, `ctb/indicators.py`, `ctb/calibration.py`, `ctb/evaluation/metrics.py`, `ctb/evaluation/validation.py`, `ctb/broker/realism.py`. **Write:** `docs/auto-trade/audit/A-ctb-addendum.md` only.
- **Check:** SQL built with f-strings/`%`/`.format` from request-derived values (trace `/api/*` query params such as `limit`, `symbol`, `run`); file paths built from request input; pickle/eval/exec/import tricks; network or subprocess; secrets written to DB or logs; unbounded `limit` (DoS); division by zero or NaN from user config that could flip a trade decision.
- **Acceptance:** each file is listed "clean" or has a finding in the AUDIT_PLAN template. Any Medium+ finding becomes a new `F-xx` task from Opus-plan before batch 3 closes.
- **Tests (for Opus-test, only if a finding appears):** `limit=-1`, `limit=10**9`, `symbol="BTCUSDT' OR 1=1--"`, `symbol` with `;`/`%`/unicode, `run=../../etc` → no SQL error, the result is bounded, and the query is parameterised.

### F-08: CSP and basic security headers on UI responses (B2-2, backend side)
- **Files:** `ctb/server.py` (add one `@web.middleware security_headers`, appended **after** `same_origin_only` in `make_app`, line 94).
- **Change:** for responses whose content type is `text/html`, set `Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`. For all responses, set `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. `'unsafe-inline'` for scripts is required because a Next static export emits inline bootstrap scripts. Removing it needs nonces/hashes and is out of scope.
- **Acceptance:** `GET /` has the CSP. `/api/*` JSON has nosniff but no CSP requirement. The guards are untouched.
- **Break risk (flag):** a CSP that is too strict blanks the UI. Verify by building `web-next` (`npm run build`) and loading `/` via `python -m ctb.server` in a browser: charts render, the WebSocket connects (CSP3 `'self'` covers same-origin `ws:`), logos from `/public` load, fonts (self-hosted by next/font) load, and the console shows no CSP violations. The UI uses `next dev` on :3000 only with F-02's flag, and the header does not affect it.
- **Tests:** `/` (with a stub `NEXT_OUT/index.html` in tmp) has a CSP containing `frame-ancestors 'none'`, `object-src 'none'`, and not `*` or `http:`; `/api/health` has nosniff; a 503 "UI not built" page also has the CSP; a 421 bad-Host response is still 421 (middleware order); HEAD `/` gets the headers.

### F-09: Electron shell hardening (B2-2, shell side)
- **Files:** `desktop/src/main.js` (menu at 330, session setup at 353, navigation handlers at 268-272).
- **Change:** (1) include `{ role: "toggleDevTools" }` only when `!app.isPackaged`; (2) add `session.defaultSession.setPermissionCheckHandler(() => false)` next to the request handler; (3) register `wc.on("will-redirect", …)` with the same body as `will-navigate`; (4) optional (B2-1): honour the the legacy custom URL scheme action handler only while `splashShown` is true. Leave `openExternal` as is (it already restricts to http/https).
- **Acceptance:** `npm start` (unpackaged) still shows DevTools. The packaged menu has no DevTools item. The app loads and the splash restart/logs/quit links work.
- **Break risk (flag):** no desktop builds run in this pipeline, so the owner verifies one packaged build per OS (menu, splash links, external links opening in the browser). The permission check handler may block clipboard/notification APIs. The UI uses neither (checked by grep: `rg -n 'navigator\.(clipboard|permissions)|Notification' web-next/components web-next/lib` → expect 0).
- **Tests (static, pytest text scan of main.js, since there is no JS test runner):** `toggleDevTools` appears only inside an `isPackaged`-guarded expression; `setPermissionCheckHandler` is present and returns false; `will-redirect` is present; `setPermissionRequestHandler` is still present; `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true` are still present (regression).

### F-10: Allowlist the env passed to the backend (B3-1)
- **Files:** `desktop/src/main.js:110-118` (`backendEnv`).
- **Change:** replace the deny regex with an allowlist compared **case-insensitively** (Windows env names vary in case, e.g. `Path`): `PATH, PATHEXT, HOME, USERPROFILE, APPDATA, LOCALAPPDATA, TEMP, TMP, TMPDIR, SYSTEMROOT, WINDIR, COMSPEC, SYSTEMDRIVE, LANG, LANGUAGE, TZ, LC_*` plus `SSL_CERT_FILE, SSL_CERT_DIR`. Proxy vars are **not** passed: `ctb/engine.py:78` uses `aiohttp.ClientSession()` with default `trust_env=False`, so they are unused. The fixed overrides (`CTB_HOME…PYTHONDONTWRITEBYTECODE`) stay as they are.
- **Acceptance:** `AWS_SECRET_ACCESS_KEY`, `GITHUB_TOKEN`, `KAIROS_API_KEY`, `HTTPS_PROXY` set in the parent are absent from the child env. The backend starts on macOS, Windows and Linux.
- **Break risk (HIGH, flag):** Python on Windows fails at socket/`random` init without `SYSTEMROOT`. A missing locale gives encoding errors. Owner verification: a packaged build per OS starts, passes `/api/health`, and fetches market data. If a CA bundle is supplied via env in corporate setups, `SSL_CERT_*` covers it.
- **Tests (static text scan, or extract the function body and run under `node -e` only if node is available, else skip):** allowlist contains `SYSTEMROOT` and `PATH`; matching is case-insensitive (`toUpperCase`/`/i`); no `CTB_|BYBIT_|KAIROS_|TYPESAFE_` name can pass (the allowlist has no such prefix); edge: `Path` (Windows casing) passes, `LC_ALL` passes, `LCX` does not, `PATH_EVIL` does not (anchored match).

### F-11: Tighten log dir/file perms after creation (B3-2)
- **Files:** `desktop/src/main.js:97-101` (`openLog`).
- **Change:** after `mkdirSync`, call `fs.chmodSync(LOG_DIR, 0o700)`. After `createWriteStream`, call `fs.chmodSync(LOG_FILE, 0o600)`. After a rotation rename, call `fs.chmodSync(LOG_FILE + ".1", 0o600)`. Wrap each in `try {} catch {}` and skip when `process.platform === "win32"`.
- **Acceptance:** an existing 0755 dir / 0644 log become 0700/0600 on next start. Windows is unchanged.
- **Tests (static scan):** three `chmodSync` calls with `0o700`/`0o600`; each is inside a try and a win32 guard; `mode: 0o600` on createWriteStream is still present.

### F-12: Pin the backend build installs (B4-1; G2-FIX-pin part 2)
- **Files:** `desktop/scripts/build-backend.mjs:26-27`.
- **Deps:** F-04 merged.
- **Change:** line 26 → `pip install --quiet pip==<ver>`, where `<ver>` is the pip in the sanctioned `.venv` (`pip --version`). Line 27 → `pip install --quiet -r <repoRoot>/requirements.txt pyinstaller==<ver>`. The PyInstaller version: **BLOCKED on the owner** to supply the version of their last good build (there is no lockfile or sanctioned resolution for it, and desktop builds are banned here). Do not guess it. PyInstaller's own deps (`altgraph`, `pyinstaller-hooks-contrib`, `packaging`, `macholib`/`pefile`/`pywin32-ctypes` per OS) stay unpinned until the owner provides a frozen resolution. Document this in a comment. (Installing `requirements.txt` also installs pinned pytest into the build venv. That is harmless: PyInstaller only bundles imported modules.)
- **Acceptance:** `rg -n '>=|--upgrade' desktop/scripts/build-backend.mjs` → 0.
- **Break risk (flag):** pinned aiohttp must have wheels for the CI runners' Python 3.12 on macOS arm64/x64, Windows and Linux. The owner verifies one `workflow_dispatch` desktop run after G1-6.
- **Tests (static):** no `>=`/`--upgrade`; `pip==` and `pyinstaller==` present with exact versions; `-r` points at the repo-root `requirements.txt`; argv is still an array (no shell string).

### F-13: Narrow macOS entitlements (B5-1)
- **Files:** `desktop/build/entitlements.mac.plist:8`.
- **Change:** remove `com.apple.security.cs.allow-unsigned-executable-memory` only (Electron ≥ 12 needs only `allow-jit`). **Keep `disable-library-validation` and document why** in the plist comment: the app is ad-hoc signed (`adhoc-sign.js`, `--sign -`), and ad-hoc signatures have no Team ID, so with library validation on, hardened runtime refuses PyInstaller's bundled `libpython`/extension dylibs and the backend will not start. It can only go once the backend is signed with the same Developer ID (a release-process task for the owner).
- **Acceptance:** the plist is still valid XML with `allow-jit`, `disable-library-validation`, `network.client`, `network.server`.
- **Break risk (HIGH, flag):** ctypes/libffi closures in the frozen Python could need W+X memory. Do **not merge** until the owner builds an ad-hoc-signed macOS arm64 (and x64 if shipped) app and confirms that the splash reaches the UI, `/api/health` is OK, and a demo-key test call works. If it fails, revert and record "accepted" in `findings/ACCEPTED.md`.
- **Tests:** parse the plist with `plistlib`: `allow-unsigned-executable-memory` absent; `allow-jit` true; `disable-library-validation` present **and** the file contains a comment mentioning ad-hoc/Team ID; no `get-task-allow`; no `com.apple.security.cs.debugger`.

### F-14: Validate server-supplied `keys_url` before rendering (C4-3)
- **Files:** `web-next/lib/safe-url.ts` (new, about 10 lines), `web-next/components/Modals.tsx:235-236`, `web-next/lib/store.ts:58`.
- **Change:** `export function safeKeysUrl(u: unknown, fallback: string): string`. It returns `u` only if `new URL(u)` succeeds, `protocol === "https:"`, `username`/`password` are empty, and `hostname` ∈ {`www.bybit.com`, `testnet.bybit.com`}. Otherwise it returns `fallback`. Use it for both hrefs and for `keysUrl` in store.ts. `ctb/broker/venue.py` is not touched (HANDOFF rule 5).
- **Acceptance:** `tsc --noEmit` and lint pass. Hrefs render unchanged for the real backend values.
- **Tests:** there is no JS test runner (YAGNI: do not add one), so use a pytest static check that `keys_url`/`venue_keys_url` only appear wrapped in `safeKeysUrl(`, plus a table of cases in `safe-url.ts` JSDoc that Opus-test mirrors in a Python re-implementation test: `javascript:alert(1)`, `JaVaScRiPt:…`, `data:text/html,…`, `http://www.bybit.com/…`, `https://evil.com`, `https://www.bybit.com@evil.com`, `https://evil.com@www.bybit.com` (hostname = www.bybit.com, username set → reject), `https://www.bybit.com.evil.com`, `https://www.bybіt.com` (IDN), `""`, `null`, `undefined`, `123`, a relative `/x` → fallback; `https://testnet.bybit.com/app/user/api-management` → itself.

### F-15: Exact-pin web-next direct deps (C6-1)
- **Files:** `web-next/package.json`, `web-next/package-lock.json` (root `packages[""]` dependency specs only, hand edit; no `npm install`).
- **Change:** replace each `^x`/`^N` range with the exact version the lock already resolves (`node_modules/<name>.version` in the lock): lightweight-charts 5.3.0, lucide-react 1.78.0, @web3icons/core 4.0.61, simple-icons 16.38.1, and the lock's resolved versions for `@types/node`, `@types/react`, `@types/react-dom`, `eslint`, `typescript`. Mirror the same strings in the lock root.
- **Acceptance:** `rg -n '"[\^~]' web-next/package.json` → 0; `npm ci --prefix web-next` succeeds (Haiku-run) with no lockfile modification (`git diff --exit-code web-next/package-lock.json` after `npm ci`); tsc/lint/build pass.
- **Break risk:** if package.json and the lock root disagree, `npm ci` fails. That is the thing to verify.
- **Tests (pytest, json stdlib):** every dependency/devDependency value in package.json is an exact semver (`^\d+\.\d+\.\d+$`); each equals `packages["node_modules/<name>"].version` in the lock; the lock root specs equal package.json; no `git+`, `file:`, `http` specs.

### F-16: Remove agent-directed boilerplate (C7-1)
- **Files:** delete `web-next/AGENTS.md`.
- **Change:** `git rm web-next/AGENTS.md`. Before deleting, check that no other file references it (`rg -n AGENTS.md -g '!docs/auto-trade/**'`). If one does, remove that reference line only.
- **Acceptance:** the file is absent and `rg -n AGENTS.md -g '!docs/auto-trade/**'` → 0.
- **Tests:** the file does not exist; no `CLAUDE.md`/`AGENTS.md` exists under `web-next/` (edge: case variants such as `agents.md`).

### F-17: Workflow least privilege and SHA pins (D1-1, D2-1): amend G1-3, no separate PR
- Add these to G1-3's acceptance: top-level `permissions: contents: read`; **each job** declares `permissions:` explicitly, where build jobs get `contents: read` and only `release` gets `contents: write`; no `write-all`. Resolve each `uses:` SHA with `gh api repos/<owner>/<repo>/git/ref/tags/<tag>`, and dereference annotated tags via `git/tags/<sha>` to get the **commit** SHA (github.com is the action host). Keep a `# vX.Y.Z` comment.
- **Extra tests (extend G1-5):** every job has a `permissions` key; only the job named `release` has `write`; a `uses: …@<40-hex>` whose comment is missing → fail; a 40-hex that is uppercase → fail (GitHub SHAs are lowercase); `uses: ./local-action` is allowed; `docker://` without a digest → fail.

### F-18: Disclose model-vendor data flow (D10-1, A-11)
- **Files:** `README.md` (one short "Privacy" paragraph near the model-key section).
- **Change:** state that the default model provider (Minara Kairos, `minara.cloud`) or Jev (`api.typesafe.ai`) receives the market state, up to 3 headlines, and open-position side/entry/unrealized PnL/minutes open on every decision, and that it receives no keys, balances or account ids. Add no URLs other than those two hosts.
- **Acceptance:** `rg -n 'https?://' ` on the diff shows no new hosts outside the baseline.
- **Tests:** README contains the paragraph with both host names; no new URL hosts outside the AUDIT_PLAN baseline appear in the diff (compare host sets before and after).

---

## Batches (file-disjoint within a batch)

| Batch | Tasks (parallel) | Files touched |
|---|---|---|
| **1** | F-01, F-02, F-03, F-04, F-07, F-09, F-14, F-16, F-18 (F-17 rides with G1-3) | models.py, engine.py, config.py, kairos/client.py · server.py, .env.example · market/context.py · requirements.txt · audit/A-ctb-addendum.md · desktop/src/main.js · web-next/lib/safe-url.ts, Modals.tsx, store.ts · web-next/AGENTS.md · README.md |
| **2** | F-05, F-06, F-08 → F-19 (serial, same agent), F-10, F-12 (owner gives the PyInstaller version), F-15, R1-f | config.py · .env.example · server.py · requirements.txt · desktop/src/main.js · desktop/scripts/build-backend.mjs · web-next/package.json + lock |
| **3** | F-11, F-13 (merge only after the owner's macOS build check), any F-xx from F-07 | desktop/src/main.js · desktop/build/entitlements.mac.plist |

G3 tasks also touch server.py, main.js, the web-next package files and README. Finish G2b batches 1-2 before G3 starts, or rebase G3 onto them. F-13 may trail into G3 because no G3 task touches the plist.

## Changes that can alter behaviour or break the build (verify before DONE)

| Task | Risk | Verify |
|---|---|---|
| F-01 | custom model URLs rejected; redirects fail | default hosts still pass `test_model` (mocked); a bad `.env` value falls back without a crash |
| F-02 | `next dev` UI loses CORS without the flag | `CTB_DEV_CORS=1` restores it; packaged app unaffected |
| F-03 | DOCTYPE feeds dropped | fixtures of the three real feed shapes still parse |
| F-08 | CSP could blank the UI | browser load of the built UI, no CSP console errors, WS connects |
| F-09 | DevTools gone in packaged build; permission checks | owner packaged smoke per OS |
| F-10 | **backend fails to start on Windows** if a needed var is missing | owner packaged smoke per OS (`/api/health`, market data) |
| F-12 | wheels may be unavailable for a pinned version on an OS | one `workflow_dispatch` desktop run after G1-6 |
| F-13 | **macOS backend may crash** without W+X memory | owner ad-hoc macOS build; revert + ACCEPTED.md if broken |
| F-15 | `npm ci` fails on a lock/package mismatch | Haiku `npm ci` + `git diff --exit-code` lock |

---

## Batch-1 fix round 1

Haiku run (ee79cc2, on CPython 3.15.1 by mistake): 3 failed, 319 passed, 1 xfailed (f09, expected). Verdicts below come from reading the code and re-running each failing test. R1-a..R1-e are file-disjoint and can run in parallel. Haiku then re-runs the full suite on 3.12 (R1-e).

| Failure | Wrong side | Why |
|---|---|---|
| f01 `test_api_empty_base_url_keeps_current["   "]` | **SOURCE** | `server.py:538` passes `body.get("base_url") or None`, and `"   "` is truthy, so it reaches `check_base_url`, which strips it to `""` and raises (400). F-01 says whitespace-only means "absent": the key is saved, the URL is not saved, and the request is not rejected. |
| f03 `test_feed_title_newlines_tabs_and_escaped_controls_are_stripped` | **TEST** | Only `URLS[0]` gets a body. `run_news` serves `""` for the other two feeds, `ET.fromstring(b"")` raises "no element found", and `news()` records `news:Cointelegraph` and `news:Decrypt` errors, so `errors == []` fails. Source is correct: checked `_clean` directly. `&#27;`/`&#127;` are dropped by `html.unescape`, `\n`/`\t`/`&#10;`/U+2028 collapse to spaces, and the output has no char < 0x20. |
| f16 `test_nothing_references_the_removed_file` | **TEST** | The only tracked hit outside `docs/auto-trade/` is the test's own docstring (`tests/test_fix_f16.py:54`), which also breaks the plan's `rg` acceptance. |

### R1-a: whitespace-only Kairos base_url = absent (source)
- **Files:** `ctb/server.py:538`, `ctb/engine.py:169-173`.
- **Change:** in `keys_kairos`, compute `raw = body.get("base_url")`. If `raw is None or raw is False or (isinstance(raw, str) and not raw.strip())`, set `base_url = None` (absent). If `raw` is any other non-str value, return 400 `"base_url must be a string"` before saving anything. Otherwise `base_url = raw` (and `check_base_url` strips it). Then call `engine.set_kairos_key(key, base_url)`. As defence in depth, the first line of `set_kairos_key` is `base_url = (base_url or "").strip() or None`. Do not change `check_base_url`: it must still raise on `""`.
- **Acceptance:** all 4 cases of `test_api_empty_base_url_keeps_current` pass (`""`, `None`, `"   "`, `False`), and so do `"\t\n"` and `"   "` (R1-b). In each case the status is 200, `save_env` gets only `KAIROS_API_KEY`, and `kairos_base_url` is unchanged. A bad URL, and `0`/`123`/`[]`/`{}`, get 400 with `.env` unchanged. All other f01 tests stay green.

### R1-b: f01 test additions (test)
- **Files:** `tests/test_fix_f01.py:293`.
- **Change:** extend the parametrize to `["", None, "   ", False, "\t\n", "   "]`. Add `test_api_non_string_base_url_rejected` parametrized over `[0, [], {}, 123]`. Each case asserts 400, `calls == []` and `.env` unchanged.
- **Acceptance:** the new cases pass on top of R1-a.

### R1-c: f03 test isolates the feed under test (test)
- **Files:** `tests/test_fix_f03.py:219-220`.
- **Change:** replace `assert errors == []` with `assert [e for e in errors if e["source"] == f"news:{SOURCES[0]}"] == []`. Keep every other assertion. Check the other tests in the file that assert `errors == []` with fewer than 3 bodies and apply the same filter (currently only `test_three_real_feed_shapes_parse`, which supplies all 3, so no change there).
- **Acceptance:** the test passes with no source change, and it still fails if `_clean` is changed to skip `_CTRL.sub` (sanity: revert locally, see red, restore).

### R1-d: f16 test must not match itself (test)
- **Files:** `tests/test_fix_f16.py:54`.
- **Change:** rewrite the docstring so it does not contain the literal file name, e.g. `"""Plan acceptance: rg for the removed file name outside docs/auto-trade/ -> 0 (tracked files)."""`. Do not add a self-exclusion, because the plan's own `rg` must also return 0.
- **Acceptance:** `git grep -n "AGENTS.md" -- . ':!docs/auto-trade/**'` → no output, and the f16 tests pass.

### R1-e: TESTRUN.md pins Python 3.12, then re-run (docs + Haiku)
- **Files:** `docs/auto-trade/TESTRUN.md:15-18` and the report template (`python:` line ~60).
- **Change:** replace `uv venv --seed .venv-test` with `rm -rf .venv-test && uv venv --python 3.12 --seed .venv-test`. If uv cannot find 3.12, use `/usr/bin/python3 -m venv .venv-test` after `/usr/bin/python3 --version` shows `3.12.x`. Add a hard gate: `.venv-test/bin/python -c 'import sys; assert sys.version_info[:2]==(3,12), sys.version'`. Stop and report if it fails; never run the suite on another minor version. The report records `.venv-test/bin/python --version`.
- **Acceptance:** a fresh run on 3.12.x after R1-a..d gives 0 failed and 1 xfailed (f09), and the report shows `Python 3.12.x`. Also re-check that `requirements.txt` installs on 3.12 from the default index (pins were frozen on 3.12, so any failure there is a real F-04 defect).

### R1-f: `colorama` not pinned (F-04 follow-up decision)
`requirements.txt` was frozen on Linux, so it omits `colorama`, which pytest needs on Windows (`sys_platform == "win32"`). On Windows, pip resolves it unpinned. **Recommendation: pin it** by adding `colorama==0.4.6 ; sys_platform == "win32"` to `requirements.txt` with a comment. It costs nothing on Linux/macOS, closes the last unpinned transitive dependency on the desktop Windows build (desktop.yml installs `requirements.txt`), and keeps a future `--require-hashes` possible. Accepting it instead would need an ACCEPTED.md entry. The better long-term option is to move `pytest` to a `requirements-dev.txt` so the shipped backend has no test deps; that is an owner call for batch 2 (F-12 touches the same install path). Acceptance: `pip install --dry-run --report - -r requirements.txt` on Windows (CI) resolves only pinned versions.

### F-19: `/api/settings` bool coercion and `/api/decisions` param parsing (F-07 addendum ADD-1, ADD-2, settings note): **batch 2**
- **Files:** `ctb/server.py:157-160` (`/api/decisions`), `:166-168` (`/api/decision/{id}`), `:175-179`, `:234-239`, `:250`, `:275` (`run`/`hours`), `:347-370` (`/api/settings`). Because it touches the same file as **F-08**, F-19 runs **serially with F-08 (same agent, after F-08)**, not in parallel.
- **Change:**
  1. `/api/settings`: stop doing `setattr(s, k, typ(body[k]))`. For each bool key (`allow_short`, `exploration_mode`), accept only JSON `true`/`false`, or the strings `"true"/"false"/"1"/"0"` (case-insensitive, stripped); any other value (`"yes"`, `2`, `null`, `[]`, `"maybe"`) → 400 with no state change. Fail closed: never coerce an unknown value to True. Run `exploration_mode` through the same strict parser (today it skips `parse_config`). For non-bool keys, set the typed values from `parse_config`'s return (merged with the current values, since it returns only changed keys). Validate everything before any `setattr`/`save_env`, so a 400 leaves both memory and `.env` untouched.
  2. Add a helper `_int_q(req, name, default, lo, hi)`. Missing → default; a non-int (`"abc"`, `"1.5"`, `"nan"`, `"../../etc"`) → 400; otherwise clamp to `[lo, hi]`. `/api/decisions` `limit`: `lo=1, hi=1000, default=100`, so `-1` → 1 and `0` → 1. `run`: `lo=1`, no clamp above, a non-int gives 400. `/api/decision/{id}` a non-int → 400 (not 500). `hours`: `float`, and anything non-finite or `<= 0` → 400; cap it at 24*365.
- **Acceptance:** none of the listed endpoints can return a 500 for any query-string value. `rg -n 'typ\(body\[k\]\)' ctb/server.py` → 0. The string `"false"` never enables a flag.
- **Tests (`tests/test_fix_f19.py`, aiohttp test client, tmp `.env`):**
  - settings: `allow_short` set to `"false"`, `"0"`, `"False "`, `false` → False, and `.env` holds the false value; `"true"`, `"1"`, `true` → True; `"yes"`, `2`, `null`, `[]`, `{}`, `"nan"` → 400, the flag is unchanged and `.env` is byte-identical. Same matrix for `exploration_mode` (also checks `CTB_EXPLORATION` is written as `0`/`1`). A mixed body with a valid `min_edge_r` and an invalid `allow_short` → 400 and **neither** is applied. Numeric keys at `nan`, `inf`, `"1e309"`, out-of-range → 400.
  - decisions: insert 1005 rows. `limit=-1` → 1 row; `limit=0` → 1; `limit=10**9` → 1000; no limit → 100; `limit=abc`, `1.5`, `nan`, `""` → 400 (or the default for `""`, to be decided and asserted). `/api/decision/abc` → 400; `/api/decision/999999` → 404.
  - run/hours: `run=../../etc`, `run=1e3`, `run=-1` → 400 (or empty for -1, assert one); `hours=abc`, `nan`, `inf`, `-5`, `0` → 400; `hours=1` → 200.
  - regression: the UI's normal `/api/settings` payload (real JSON bools and numbers) behaves exactly as before.
- **Owner confirm:** "fail closed (400) on unknown bool strings" is a behaviour change for scripted clients (HANDOFF rule 6, trading-safety flag).

Batch 2 row update: add **F-19** (server.py, serial after F-08) and **R1-f** (requirements.txt; disjoint from the rest of batch 2).

---

## Batch-2 fix round 2

Haiku run on CPython 3.12: 1028 passed, 3 failed, 8 xfailed (xfails all expected: f09 + the two strict F-19 out-of-scope xfails). All 3 failures are in `tests/test_fix_f19.py`; verdicts from reading `ctb/server.py` `_int_s`/`_int_q`/`_hours_q`, `ctb/evaluation/metrics.py`, and reproducing on `.venv-test`. R2-a and R2-b are file-disjoint and can run in parallel; R2-c follows them.

| Failure | Wrong side | Why |
|---|---|---|
| `test_decisions_limit_clamped[limit11-1000]` (`"9"*400`) | **SOURCE** | F-19 change 2: "a non-int → 400; **otherwise clamp to [lo, hi]**". `"9"*400` is a well-formed int, so it must clamp to 1000. `_int_s` applies the int64 range check (added for SQLite binding of the *unbounded* `run` and `id`) before `_int_q` clamps, so a bounded param is rejected for a value it would have clamped anyway. |
| `test_decisions_limit_clamped[limit12-1000]` (`2**63`) | **SOURCE** | Same cause. |
| `test_validation_report_injection_shaped_strings_are_bound[params1-/api/report]` | **SOURCE** (robustness bug, not injection) | `/api/report` ignores `tf` entirely, so this is just `GET /api/report` on a DB with 10 ok decisions whose `request_bytes` is NULL. `metrics.py:221` guards on `if ok` but averages the *filtered* list `[... if d["request_bytes"]]`, which is empty → `StatisticsError` → 500. Reproduced with **no params**: `GET /api/report` and `GET /api/metrics` both 500 on that DB; an empty DB or a filter that matches nothing (`hours=1`, bad `model`) is 200 because then `ok == []`. Legacy rows / rows without `request_bytes` hit it in real use. |

**Clamp vs 400 for huge well-formed integers:** clamp. The plan says clamp for anything that parses as an int, the param has a hard upper bound so the value never reaches SQLite, and `-1`/`0`/`10**9` already clamp. A 400 at 2**63 but a clamp at 2**62 would be an arbitrary seam with no security benefit. The security-relevant limits stay: (1) a non-int is 400; (2) Python's 4300-digit `int()` cap still makes `"9"*5000` a 400 (pinned by `test_decisions_bad_limit_is_400`; this bounds parse cost and is accepted as the length guard); (3) params with **no** upper bound (`run`) and path ids (`/api/decision/{id}`) keep the int64 check → 400, because they are bound into SQLite.

### R2-a: bounded int params clamp before the int64 check (source)
- **File:** `ctb/server.py` `_int_s` / `_int_q` (~L185-199).
- **Change:** split parsing from the range check. Add `_parse_int(raw, name) -> int` = `int(str(raw).strip())`, `ValueError` → the existing 400 JSON (`"{name} must be a whole number"`). `_int_s(raw, name)` = `_parse_int` + the existing `-2**63 <= v < 2**63` check (still used for `/api/decision/{id}`). `_int_q`: `v = max(lo, _parse_int(raw, name))`; if `hi is not None` return `min(v, hi)`; else (unbounded, i.e. `run`) apply the int64 check and 400 if out of range. No other behaviour change.
- **Acceptance:** `limit` `"9"*400`, `2**63`, `10**9` → 200 with 1000 rows; `-(2**63)` and `"-"+"9"*400` → 1 row; `"9"*5000` → 400; `run=2**63` → 400 on all 4 RUN_ENDPOINTS; `/api/decision/9223372036854775808` → 400. Whole `test_fix_f19.py` green apart from the 2 strict xfails.

### R2-b: empty-subset averages in metrics return None (source)
- **File:** `ctb/evaluation/metrics.py:221` (and the same pattern at `:385`).
- **Change (L221):** compute `rb = [d["request_bytes"] for d in ok if d["request_bytes"]]` and set `"request_bytes_mean": _r4(statistics.fmean(rb)) if rb else None`, matching `input_tokens_mean` on the line above. **L385** has the same bug (guarded on `trades`, averages the `ev_r is not None` subset): `ev = [t["ev_r"] for t in trades if t["ev_r"] is not None]`, `"avg_predicted_ev_r": _r4(statistics.fmean(ev)) if ev else None`. No other changes; `report.render` must already tolerate `None` here (check it formats `None` without a `TypeError`; if not, render `n/a` at that spot only).
- **Acceptance:** `GET /api/metrics` and `GET /api/report` with no params on a DB of ok decisions with NULL `request_bytes` → 200, `ops.request_bytes_mean` is `null`; with closed trades whose `ev_r` are all NULL → 200, `avg_predicted_ev_r` is `null`. `rg -n 'fmean\(\[.* if .*\]\)\) if ok' ctb/evaluation/metrics.py` → 0.

### R2-c: test changes (test, Opus-test)
- **File:** `tests/test_fix_f19.py`. No change to the 3 failing cases: they stay as written and must pass after R2-a/R2-b.
- **Add:** `test_metrics_and_report_with_unscored_decisions_are_200` parametrized over `["/api/metrics", "/api/report"]`, no params, `_engine(tmp_path, seed=10)` → 200 (this is the real bug; the injection test only hit it by accident). Add one case with a closed trade row whose `ev_r` is NULL for `/api/metrics` → 200 and `avg_predicted_ev_r is None`.
- **Add:** `test_run_int64_overflow_is_400` over RUN_ENDPOINTS with `run=str(2**63)` → exactly 400 (tightens `test_run_outside_int64_is_not_500`, which accepts 200 or 400), and `limit="-"+"9"*400` → 200 with 1 row in the clamp parametrize.
- **Note in the injection test docstring:** `/api/report` does not read `tf`, so the `tf` case only proves the endpoint does not fail; binding of `tf` is covered by the `/api/metrics` and `/api/validation` cases.
- **Acceptance:** Haiku re-runs the full suite on 3.12 → **0 failed, 8 xfailed**, passed = 1031 + the new cases, exit 0.
