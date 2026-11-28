# G2b batch 1: test run (Haiku-run)

Scope: the full offline suite in `tests/`, including the new batch-1 files
`tests/test_fix_f01.py`, `f02`, `f03`, `f04`, `f09`, `f14`, `f16`, `f18`. (F-07 was a docs-only review and has no test.)

Haiku-run executes these commands exactly, without editing any code or test. The tests are offline. They use fake keys,
`tmp_path` files and aiohttp test servers bound to `127.0.0.1`. They never touch the real `.env` or `~`.
Some tests call `git show/diff 34be114` and `git ls-files`, and skip if git or that commit is unavailable.
`test_fix_f14.py` runs the real `safe-url.ts` under `node` only if `node` is on PATH, and skips otherwise.

## Commands

```bash
cd /home/vijay_buckleson_com/auto-trade/calibrain-harness
python3 --version                                   # record it in the report (HANDOFF expects 3.12)
rm -rf .venv-test && uv venv --python 3.12 --seed .venv-test   # if uv cannot find 3.12: /usr/bin/python3 --version must show 3.12.x, then /usr/bin/python3 -m venv .venv-test
.venv-test/bin/python -c 'import sys; assert sys.version_info[:2]==(3,12), sys.version'   # hard gate: on failure stop and report; never run the suite on another minor version
uv pip install --python .venv-test/bin/python -r requirements.txt   # default index only: no --index-url/--extra-index-url
.venv-test/bin/python -m pytest -q
echo "exit code: $?"
```

Do not add flags such as `-x`, `-k` or `--lf` to the first run. Run the full suite. If something fails, also run the
failing file alone, with verbose output, for the report:

```bash
.venv-test/bin/python -m pytest -q -rA tests/test_fix_fNN.py 2>&1 | tail -n 80
```

Do not run `scripts/kairos_smoke.py`, `scripts/testnet_smoke.py`, desktop builds, or `npm` in this run.

## What a pass looks like

- The last line looks like `NNN passed, M skipped, 1 xfailed in XX.XXs`, and the exit code is `0`.
- **xfailed (expected):** `test_fix_f09.py::test_optional_splash_actions_only_while_splash_shown`. F-09 item (4)
  is optional and was not implemented. An `XPASS` for it is also fine (it is non-strict).
- **Skips (acceptable):**
  - `test_fix_f14.py::test_real_function_agrees_with_mirror_under_node` if `node` is not installed.
  - The git-based checks in f02, f16 and f18, if git or commit `34be114` is missing.
  - `test_fix_f04.py::test_pinned_closure_matches_installed_environment` if not run inside `.venv-test`.
  Report every skip with its reason (`-rs`).
- There must be no `error` entries. An error is a collection or fixture failure, which is different from a failure.

## Failures expected on the current code

None. The only expected non-pass is the single xfail above. The earlier whitespace-`base_url` deviation was fixed in R1-a.

## How to report a failure

Post a report with these parts, one block per failing test:

```
command:    .venv-test/bin/python -m pytest -q
exit code:  1
summary:    <the final pytest summary line>
python:     <.venv-test/bin/python --version>  (must be 3.12.x)

FAILED tests/test_fix_f03.py::test_exactly_2_mib_is_parsed
  assertion: <the assert line and the E-lines pytest printed, e.g. "assert [] == ['Bitcoin padded']">
  suspected source: ctb/market/context.py:116   (file:line the test exercises; see the map below)
```

Then add the last 50 lines of the full-run output. Do not edit code or tests, and do not retry with different flags to
make a test pass. If a test looks wrong, say so in the report for Opus-plan.

### Test file → source under test

| Test file | Source (file:line on master after batch 1) |
|---|---|
| `test_fix_f01.py` | `ctb/models.py:15-44` (`check_base_url`, `_env_base_url`), `ctb/models.py:68-72` (`ModelSpec.base_url`), `ctb/config.py:155`, `ctb/engine.py:169-181` (`set_kairos_key`), `ctb/server.py:531-540`, `ctb/kairos/client.py:148-149` |
| `test_fix_f02.py` | `ctb/server.py:38-90` (`_dev_origins`, `_allowed_origin`, `dev_cors`, `same_origin_only`), `ctb/server.py:641-643` (`/ws`), `.env.example:88` |
| `test_fix_f03.py` | `ctb/market/context.py:47-52` (`MAX_FEED_BYTES`, `_clean`), `ctb/market/context.py:110-140` (`news`) |
| `test_fix_f04.py` | `requirements.txt` |
| `test_fix_f09.py` | `desktop/src/main.js:254` (webPreferences), `:269-274` (navigation guards), `:279-284`, `:332` (menu), `:355-356` (permission handlers) |
| `test_fix_f14.py` | `web-next/lib/safe-url.ts`, `web-next/components/Modals.tsx:236-237`, `web-next/lib/store.ts:59` |
| `test_fix_f16.py` | `web-next/` (deleted `AGENTS` file) |
| `test_fix_f18.py` | `README.md:164-169` (Privacy paragraph) |

## G2b batch 2: new test files (Opus-test)

New files: `tests/test_fix_f05.py`, `f06`, `f08`, `f10`, `f15` (F-19 tests are written separately). Same commands as
above; the full suite still runs with plain `.venv-test/bin/python -m pytest -q`. All offline, fake keys, `tmp_path` only.

### Failures expected on the current code (suspected source bug, not a test bug)

- `test_fix_f08.py::test_index_built_ui_has_csp_and_base_headers` and
  `test_fix_f08.py::test_head_index_gets_headers[built_ui]`: **expected to FAIL** (no `Content-Security-Policy`).
  Suspected source: `ctb/server.py` `_harden` (`if resp.content_type == "text/html"`). `GET /` with a built UI returns
  `web.FileResponse(NEXT_OUT / "index.html")`, and aiohttp 3.14 `FileResponse` only sets its Content-Type inside
  `prepare()` (aiohttp `web_fileresponse.py` ~L384), which runs *after* the middleware returns. At middleware time
  `resp.content_type` is the default `application/octet-stream`, so the real UI page never gets the CSP; only the
  503 "UI not built" page does. Possible fix for Opus-plan: in `index`, pass `headers={"Content-Type": "text/html"}`
  (or set the CSP for `FileResponse`s whose path ends in `.html`). The 503 and HEAD-503 variants should pass.

### Skips (acceptable)

- `test_fix_f10.py::test_real_backend_env_under_node` if `node` is not on PATH.
- `test_fix_f15.py::test_same_dependency_names_as_base_and_within_old_ranges` and
  `test_fix_f15.py::test_lock_changed_only_in_root_specs` if git or commit `b0fb33d` is unavailable.
- In `test_fix_f05.py`, the POSIX-mode/symlink tests skip on Windows only.

### Test file → source under test (batch 2)

| Test file | Source |
|---|---|
| `test_fix_f05.py` | `ctb/config.py` `_init_home` (seed O_EXCL write), `save_env` (tmp unlink + O_EXCL 0600 + replace) |
| `test_fix_f06.py` | `.env.example` `CTB_SYMBOLS` line and comment; `ctb/config.py` `Settings.symbols` default |
| `test_fix_f08.py` | `ctb/server.py` `_CSP`, `_harden`, `security_headers`, `make_app` middleware list, `index` |
| `test_fix_f10.py` | `desktop/src/main.js` `ENV_ALLOW`, `backendEnv`, `startBackend` spawn |
| `test_fix_f15.py` | `web-next/package.json`, `web-next/package-lock.json` (`packages[""]`) |

## F-19 (`tests/test_fix_f19.py`, written against f49c592)

Expected failures on the current code (suspected source bugs, plan says "no 500"):
- `test_settings_huge_json_integer_is_400_not_500[*]`: `parse_config` (`ctb/config.py:497-500`) catches only `TypeError/ValueError`; `float(10**400)` raises `OverflowError` -> 500.
- `test_settings_max_positions_infinity_is_400_not_500[*]`: `ctb/server.py:405-408` `int(float('inf'))` raises `OverflowError` (not caught) -> 500.
- `test_decision_out_of_int64_id_is_not_500[*]` and `test_run_outside_int64_is_not_500[*]`: `_int_s` has no int64 bound and `run` has no upper clamp; SQLite raises `OverflowError` binding `2**63` -> 500.

Expected xfail (strict), outside F-19 scope: `test_settings_malformed_json_is_400_not_500` (`req.json()` decode error -> 500) and `test_settings_bad_probe_rate_rejected_before_anything_applied` (`probe_rate` parsed with bare `float()` after `setattr`/`save_env`, so a bad value gives 500 with settings already applied).

After Batch-2 fix round 2 (R2-a..c in FIXES.md): **0 failed, 8 xfailed** (f09 + the two strict F-19 xfails above, all params). The three round-2 failures (`test_decisions_limit_clamped[limit11/limit12]`, `test_validation_report_injection_shaped_strings_are_bound[params1-/api/report]`) must pass; any failure in them, or in the new R2-c tests, is a regression.

Plan-vs-code choices the tests pin:
- Bounded int params (`limit`) clamp any well-formed integer, however large (`"9"*400`, `2**63` -> 1000); only a non-int or a >4300-digit string (Python's `int()` cap) is 400. Unbounded `run` and `/api/decision/{id}` outside int64 -> 400.
- JSON integers `0`/`1` for `allow_short`/`exploration_mode` -> 400 (plan accepts only JSON bools and the strings `"true"/"false"/"1"/"0"`).
- `limit=""` / `run=""` / `hours=""` -> default; whitespace-only (`"  "`, `"\t"`) -> 400 (unlike F-01, where whitespace means absent).
- `run=-1` and `run=0` clamp to run 1 -> 200 (empty), not 400.
- Repeated params: the first value wins (`limit=5&limit=abc` -> 5 rows).
- `int()` accepts non-ASCII decimal digits (`"١٢"`, `"１２"`), `+3` and surrounding spaces; the unicode test accepts 200 (12 rows) or 400.
- `max_positions` float `2.7` is still silently truncated to 2 (not tested; not in plan).

## G1-5 + F-17 (`tests/test_ci_config.py`, written against 6591d06)

Static, offline, stdlib-only line scan of `.github/workflows/*.yml` (no PyYAML, no network, no git). Same commands as
above; it runs in the plain `.venv-test/bin/python -m pytest -q`. Source under test: `.github/workflows/ci.yml`,
`.github/workflows/desktop.yml` (and the absence of `site.yml`).

Expected on the current code: **all pass, no skips, no xfails.** The negative self-tests feed mutated synthetic
snippets (and mutated copies of the real files) to the same checker functions and must pass too; a failure there means
the checker stopped catching a reintroduced `@v4`, `pull_request_target`, uppercase SHA, `write-all` or second write job.
The SHAs are not checked against GitHub here; at 6591d06 all six pins were resolved by hand with `gh api` and match the
`# vX.Y.Z` tag commits.

Plan-vs-code choices the tests pin (raise to Opus-plan if one looks wrong):
- The version comment must be exactly `# vX.Y.Z` (three parts); `# v4` fails.
- A `push` trigger with no `branches`/`branches-ignore` filter fails (a bare `push` also fires on tag pushes).
- The injection check flags `${{ github.head_ref }}` in a `run:` value as well as `${{ github.event...}}`; the same
  expressions in `env:` are allowed.
- `ci.yml` must have exactly `branches: [master]` on both triggers, `contents: read` on every job, and
  `concurrency.cancel-in-progress: true`; extra jobs beyond `python`/`web` are allowed.
- `desktop.yml` must trigger only on `workflow_dispatch`, and `release` keeps its `if: startsWith(github.ref, 'refs/tags/v')`.
- The same action at the same version comment must use one SHA across all workflows.

In GitHub CI (`actions/checkout`, depth 1), the git-based tests in other files (commits `34be114`, `b0fb33d`) skip as
documented above; `node`-based tests run because `web` is a separate job, so in `python` they skip unless node is preinstalled.

## G3-7 + F-11 (`tests/test_branding.py`, `tests/test_fix_f11.py`, written against 654be34)

Static, offline, stdlib only. Same commands as above. Also updated: `tests/test_fix_f05.py` (`SEED_HEAD` now
`# auto trade settings and keys. ...`, matching `ctb/config.py`) and `tests/test_fix_f09.py` (optional splash-gating
xfail now names `autotrade://`; still `xfail(strict=False)`, so XPASS or XFAIL are both fine).

Expected on the current code: **all pass, no xfails**. One possible skip: `test_package_and_lockfile_root_names[*]`
skips only if a `package-lock.json` is missing.

`test_branding.py` pins:
- Repo walk = `git ls-files` (tracked files only) when git and `.git` exist, else `os.walk` skipping `.git`,
  `.venv-test`, `.venv`, `.claude`, `node_modules`, `__pycache__`, build output. Old-brand matches are allowed only in
  `LICENSE`, `docs/auto-trade/**`, `web-next/public/**`, lockfiles (`*-lock.json`, `yarn.lock`, ...), the test file
  itself, and exactly one README line starting `auto trade is derived from calibrain-harness` and containing `MIT`.
  An untracked file containing the old brand fails only in the os.walk fallback.
- LICENSE sha256 `625e098a...397e` (= `git show 34be114:LICENSE`).
- `/api/health` `app` in `ctb/server.py` == the single `h.app === "..."` in `desktop/src/main.js` == `auto-trade`.
- `site/index.html` relative `media/x` / `brand/x` (and `github.io/auto-trade/media/x`) are resolved as `docs/media/x`
  / `docs/brand/x` (the site deploy copies them next to the page); every such path and every `docs/brand|media/` path
  in README must exist.
- Desktop: name/productName/appId/artifactName `auto-trade-${os}-${arch}.${ext}`, dmg title, nsis shortcutName; site
  BUILDS file names follow the artifact pattern; `autotrade://` in main.js and splash.html, no old-brand scheme.
- SVGs in `docs/brand/`: well-formed XML, root `svg`, no `<script`, `on*=` handlers, `<foreignObject`, `@import`,
  external/`javascript:`/`data:` href or `url(http`; every `href` attribute must be a `#fragment` (xmlns is allowed).
- Every `"User-Agent": "..."` under `ctb/` contains `auto-trade/<ver>` (today only `ctb/market/context.py`).

`test_fix_f11.py` pins: inside `openLog`, exactly three `fs.chmodSync` calls (`LOG_DIR, 0o700`; `LOG_FILE + ".1", 0o600`;
`LOG_FILE, 0o600`), each with `try` as the innermost block, an empty `catch`, and an enclosing `if` whose condition is
`process.platform !== "win32"`, a const defined that way (`posix`), or `!X` where `X = process.platform === "win32"`.
Order: dir chmod after `mkdirSync`, rotated chmod between `renameSync` and `createWriteStream`, file chmod after
`createWriteStream`; `mode: 0o700` / `mode: 0o600` on creation stay.

## Credits + old-brand scrub (`tests/test_credits.py`, updated `tests/test_branding.py`, written against 589a812)

Static, offline, stdlib only. Same commands as above. Not run by the test-writer (py_compile only).

`test_branding.py` now (owner decision: original author details live only in LICENSE):
- Whole-file exemptions: `LICENSE`, `tests/test_branding.py`, lockfiles, `web-next/public/coin-*`. `docs/auto-trade/**`
  and the other `web-next/public/` files are scanned. README has no exemption (`test_readme_has_no_old_brand`).
- Line exemptions (regex fullmatch on the stripped line, each at most once, only in `docs/auto-trade/TESTRUN.md`): the
  local `cd` checkout path in Commands, and the old G3-7 README note above. Everything under README, `site/`,
  `desktop/`, `ctb/`, `web-next/`, `.github/`, `.env.example` must be fully clean (`test_product_surfaces_fully_clean`).
- `test_old_brand_scan_selftest` is the negative self-test (duplicate line, extra text, other files all fail).

`test_credits.py` pins: README `Built by <a href="https://github.com/buckleson">buckleson</a>` in the first 40 lines;
`site/index.html` `<footer>` has the same link; `desktop/package.json` `author == "buckleson"` and
`build.copyright` contains `2026 buckleson`; `web-next/package.json` `author == "buckleson"`; exactly one top-level
`app.setAboutPanelOptions` before `app.whenReady`, with `copyright: "Built by buckleson"`, credits naming no original
author or "derived from", URLs only under github.com/buckleson; TopBar `<a>` to `https://github.com/buckleson/auto-trade`
with `target="_blank"` and `rel` containing `noopener`; the six touched files add no URL whose host is new vs
`git show 2b15bec~1:<file>` (new github.com URLs must be under `/buckleson`; skips without git); LICENSE LF sha256.

Expected failure on 589a812: `test_desktop_package_author_and_copyright`. 2b15bec put `"copyright"` at the top level
of `desktop/package.json` (mis-indented), not under `build`, where electron-builder reads it. Fix: move it into `build`.
