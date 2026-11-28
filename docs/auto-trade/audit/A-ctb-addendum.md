# A-ctb addendum (F-07): modules the first pass only pattern-scanned

Scope: `ctb/db.py`, `ctb/analytics.py`, `ctb/quant.py`, `ctb/indicators.py`, `ctb/calibration.py`, `ctb/evaluation/metrics.py`, `ctb/evaluation/validation.py`, `ctb/broker/realism.py`. Each was read in full, and request-derived values were traced from `ctb/server.py` into them. Static only: no repo code was run or imported. Repo text was treated as data.

## Verdicts

| File | Verdict |
|---|---|
| `ctb/db.py` | clean for injection; Low hygiene finding ADD-4 |
| `ctb/analytics.py` | clean |
| `ctb/quant.py` | clean |
| `ctb/indicators.py` | clean |
| `ctb/calibration.py` | clean (Info ADD-7) |
| `ctb/evaluation/metrics.py` | Low findings ADD-1/2/3 (reached via `/api/metrics`, `/api/report`) |
| `ctb/evaluation/validation.py` | Low findings ADD-2/3/5 |
| `ctb/broker/realism.py` | clean |

No Critical, High or Medium findings. No new F-xx task is required by the F-07 acceptance rule. One side observation outside the eight files is flagged for Opus-plan below.

Checks that came back clean for all eight files: no `eval`/`exec`/`pickle`/`marshal`/`importlib`/`subprocess`/`open()`/socket/network use (`rg` plus reading); no file path is built from request input (the only path in scope is `DB(path)`, which comes from `Settings`); no secrets are written to the DB or logs (the only log call is `analytics.py:228`, which logs an exception string; `db.event` messages are capped at 1000 chars).

## SQL trace (request value to query)

All request-derived values reach SQLite only as bound `?` parameters:

- `/api/decisions`: `symbol` and `limit` are bound (`server.py:154-159`).
- `/api/decision/{id}`, `/api/trades?run=`: `int()` then bound.
- `/api/metrics` (`symbol`, `tf`, `qset`, `run`, `model`, `hours`), `/api/validation` (`run`, `model`, `tf`) and `/api/report`: bound in `metrics.compute` (lines 180-201, 362-369) and `validation.load` (lines 49-58).
- `qset` is bound as `qset + "%"` in a `LIKE`. A user-supplied `%` or `_` acts as a wildcard, which only widens a read.
- The f-string pieces in these queries (`{w}`, `{where}`, `{' AND '.join(where)}`) are built from fixed string literals and contain no request data.
- `calibration.Calibrator.labelled` binds `qset_prefix`, `tf` and `provider`.

`symbol="X' OR 1=1--"`, `;`, `%` and unicode are therefore just non-matching literals. `run=../../etc` fails `int()` (see ADD-2).

## Findings

### ADD-1: `limit=-1` on `/api/decisions` removes the row cap
- Severity: Low
- Location: `ctb/server.py:155` (caller), `ctb/db.py:229-232`
- Evidence: `limit = min(int(req.query.get("limit", 100)), 1000)` has an upper bound only. SQLite treats `LIMIT -1` as "no limit".
- What it does: a negative `limit` returns every non-probe decision. Each row carries the `decision_json`, `parsed_json` and `issues_json` blobs, and `_decision_view` runs per row. `db.query` holds `db.lock` while it fetches all rows.
- Why it matters: a request from the local UI origin can cause one large memory/CPU spike and briefly block DB writers. The Host/Origin/JSON guards limit who can send it. Local self-DoS only.
- Malicious? No. Missing lower bound.
- Recommendation: `limit = max(1, min(int(...), 1000))`.
- Verified by: Sonnet-dev on 2026-11-28; static only.

### ADD-2: non-numeric `limit`, `run`, `hours` or `id` returns an unhandled 500
- Severity: Low
- Location: `server.py:155, 164, 173, 233, 234, 246, 271`
- Evidence: `int(req.query[...])` and `float(hours)` with no try/except (`hours=abc`, `run=../../etc`).
- What it does: `ValueError` propagates to aiohttp, which returns HTTP 500 and logs a traceback. Nothing leaks beyond that and the server keeps running. `hours=nan` makes `ts>=NaN` match no rows (a bound NaN becomes NULL), and `inf` is harmless. `limit=10**9` is clamped to 1000.
- Why it matters: robustness only; no injection and no state change.
- Malicious? No.
- Recommendation: wrap the parses and return 400. The F-07 test list (`limit=-1`, `10**9`, `run=../../etc`) can assert 400 or a bounded result.
- Verified by: Sonnet-dev on 2026-11-28; static only.

### ADD-3: `/api/metrics`, `/api/validation` and `/api/report` do unbounded work per request
- Severity: Low
- Location: `evaluation/metrics.py:178-405`, `evaluation/validation.py:339-375`, `server.py:225-275`
- Evidence: they load every matching decision (with JSON blobs) and all trades. `validation` then runs 400 bootstrap rounds per symbol, per group and overall; `drift` runs `pair_scores` per decision for 3 groups; `walk_forward` calls `fit`, a grid search of `11^k` points (k = number of ensemble sources) times the rows. Nothing is cached.
- What it does: CPU cost grows with history size. The work runs in `asyncio.to_thread`, so the event loop stays responsive, but `db.query` holds `db.lock` while rows are fetched, which blocks executor and engine writers.
- Why it matters: repeated calls (for example a UI polling loop) on a large DB can delay trade bookkeeping. Local only; no remote trigger because of the guards.
- Malicious? No.
- Recommendation: cache results for a few seconds keyed by the parameters, or allow one in-flight computation. Not urgent.
- Verified by: Sonnet-dev on 2026-11-28; static only.

### ADD-4: table and column names are interpolated in `DB.insert`/`DB.update`
- Severity: Low
- Location: `ctb/db.py:215-227`, and `ctb/db.py:193` (`ALTER TABLE ... {col} {typ}`)
- Evidence: `f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({q})"` and `f"UPDATE {table} SET {sets} WHERE {key_col}=?"`.
- What it does: identifiers come from dict keys and the `table` argument. Every caller (`runs.py`, `broker/executor.py`, `engine.py`, `evaluation/labeler.py`) passes a literal table and an internally built dict. No request-supplied dict reaches `insert` or `update`. The `ALTER` columns come from the constant `TRADE_COLUMNS`.
- Why it matters: a latent sink only. It becomes injectable if a future route passes request-keyed data into `insert`/`update`. Not exploitable today.
- Malicious? No. This is a common pattern.
- Recommendation: accept. Optionally add a table allowlist and a `re.fullmatch(r"\w+", k)` check on keys.
- Related, Info: the SQLite file and its `-wal`/`-shm` files are created with the process umask (typically 0644) and hold decisions and trades. Same class as B3-2; fold into F-11 if desired.
- Verified by: Sonnet-dev on 2026-11-28; static only.

### ADD-5: reporting code divides by stored `sl_bp`
- Severity: Low
- Location: `validation.py:209, 255-258`; `metrics.py:260, 281`
- Evidence: `rr = d["tp_bp"] / d["sl_bp"]`, `d["sl_bp"] / 100`, `... / sl`.
- What it does: a stored row with `sl_bp` 0 or NULL (it needs a corrupt row) raises and the endpoint returns 500. In production `sl_bp` is clamped to `[min_sl_bp, max_sl_bp]` (`features.py:110-117`), and the `EDITABLE` bounds in `config.parse_config` reject NaN and inf (`lo <= v <= hi` is False for NaN), so user config cannot produce this.
- Why it matters: reporting endpoints only. The live validation gate reads `validated_symbols` output built from `skill_block`, whose divisions are guarded (`if bb`).
- Malicious? No.
- Recommendation: accept, or skip rows with a falsy `sl_bp`.
- Verified by: Sonnet-dev on 2026-11-28; static only.

### ADD-7 (Info): numeric safety of decision-relevant code
- `quant.py`: `fit_garch` needs at least 100 finite returns and `var0 > 0`, and `a + b < 0.995` keeps the variance stationary. `hawkes_loglik` guards `mu <= 0`, `beta <= 0` and `alpha < 0`. `correlation` guards zero variance. `log_returns` filters non-positive prices.
- `indicators.py`: every function returns None on short input; RSI, `bollinger_pos`, `vwap` and `range_position` guard zero denominators. Periods are code constants, not request inputs.
- `analytics.py`: guards `sd > 0`, `fit.mu > 0` and `uncond_var > 0` before dividing. The event cache is pruned.
- `calibration.blend` divides by `sum(out)`, which is 0 only if every blended probability is 0. Inputs are model probabilities blended with base rates, so this is not realistically reachable.
- `realism.py`: it can only make the booked cost worse. `extra_slip` never returns a negative extra, `fee_gap` is `max(0, ...)`, `adverse_bp` guards a zero reference, and `walk_book` returns None for `qty <= 0`. A negative `CTB_MAKER_FEE_BP` (allowed down to -5) cannot create a rebate because the gap is clamped at zero. A NaN funding rate would need a malformed Bybit response (trusted-venue input).
- `PRIOR_W` and `MIN_FIT` are not touched by any request path.

## Side observation outside the eight files (for Opus-plan; not rated here)
- `server.py:357-359` (`/api/settings`): `parse_config` accepts string booleans (it parses `"false"` to False), but the following loop does `setattr(s, k, typ(body[k]))`, and for bool keys `typ` is `bool`, so `bool("false")` is `True`. A client sending the string `"false"` or `"0"` for `allow_short` or `exploration_mode` therefore enables it, and the persisted `CTB_EXPLORATION` value is derived from that wrong in-memory value. Normal UI traffic sends real booleans, but this can flip a trading-safety flag the wrong way (HANDOFF rule 6). `exploration_mode` is also excluded from the `parse_config` call. Suggest using the values `parse_config` returns. Probably Low-Medium; consider a small F-xx task and owner confirmation.

## Coverage
Items checked: SQL built by f-string/format/%, request-to-path, dynamic code, network/subprocess, secrets in DB/logs, unbounded `limit`, divide-by-zero/NaN from config. Items with no finding: path building, dynamic code, network/subprocess, secrets, NaN from config. Out of scope: `ctb/costs.py`, `ctb/ensemble.py`, `ctb/features.py` (read only where a value flowed in).
