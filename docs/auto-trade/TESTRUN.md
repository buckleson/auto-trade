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

## Failures expected on the current code (plan vs code deviations)

- `test_fix_f01.py::test_api_empty_base_url_keeps_current["   "]`: the plan (FIXES.md F-01) says a whitespace-only
  `base_url` sent to the API is treated as "no base_url". The code sends `"   "` to `check_base_url` and returns 400.
  The suspected source is `ctb/engine.py:171` (`if base_url:`), or `ctb/server.py:538`
  (`body.get("base_url") or None` does not strip).

Report it like any other failure. Opus-plan decides whether it becomes a fix task or a plan amendment.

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
