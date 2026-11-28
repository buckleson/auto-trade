# Audit D: CI, scripts, site, docs, git history

Static, read-only. Date: 2026-11-28. Verified by: Audit-D agent (git/rg only; nothing executed).
Scope: `.github/`, `scripts/`, `site/`, `docs/`, `tests/`, `.env.example`, `README.md`, `ANALYSIS.md`, full `.git` (297 commits, 1 branch, 2 tags).

### D1-1: Desktop workflow has contents:write at workflow level
- Severity: Medium
- Location: .github/workflows/desktop.yml:9-10
- Evidence: `permissions:\n  contents: write # publish a release...`; triggers are only `workflow_dispatch` and `push: tags v*`.
- What it does: Every job (including the 3 build jobs that run `npm ci`, `pip install`, PyInstaller) gets a write-scoped GITHUB_TOKEN. Only the `release` job needs it.
- Why it matters: A compromised npm/pip dependency in a build job could push to the repo or tamper with releases. Not triggerable by outside PRs (no pull_request / pull_request_target; no `github.event.*` in `run:`).
- Malicious? No, standard convenience
- Recommendation: Set top-level `contents: read`, grant `contents: write` only on the `release` job.
- Verified by: Audit-D on 2026-11-28; static only

### D1-2: site.yml permissions and triggers
- Severity: Info
- Location: .github/workflows/site.yml
- Evidence: `contents: read, pages: write, id-token: write`; push to master with path filter + dispatch. Copies only site/index.html, favicon.svg, two media files.
- What it does: Standard GitHub Pages deploy. No untrusted expressions in `run:`.
- Why it matters: Scope is the minimum for Pages.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D2-1: Actions are tag-pinned, not SHA-pinned
- Severity: Medium
- Location: .github/workflows/*.yml
- Evidence: checkout@v4, setup-python@v5, setup-node@v4, upload-artifact@v4, download-artifact@v4, softprops/action-gh-release@v2 (third party), configure-pages@v5, upload-pages-artifact@v3, deploy-pages@v4
- What it does: Mutable tags resolve at run time. softprops/action-gh-release is third-party and runs in a job holding contents:write.
- Why it matters: Upstream tag hijack would run with release-write token.
- Malicious? No
- Recommendation: Pin to commit SHAs (at least softprops); enable Dependabot for actions.
- Verified by: Audit-D on 2026-11-28; static only

### D2-2: CI installs unpinned Python deps into the release build
- Severity: Medium
- Location: .github/workflows/desktop.yml (Backend tests step: `pip install -r requirements.txt`; Freeze step: scripts/build-backend.mjs, see audit B4)
- Evidence: requirements use `>=` ranges (per plan A13); npm steps use `npm ci` with lockfiles (good).
- What it does: Shipped installers bundle whatever latest aiohttp/pyinstaller resolve to at build time.
- Why it matters: Non-reproducible binaries; supply-chain exposure.
- Malicious? No
- Recommendation: Pin with hashes / constraints file.
- Verified by: Audit-D on 2026-11-28; static only

### D3-1: Secrets use limited to signing
- Severity: Info
- Location: .github/workflows/desktop.yml:55-63
- Evidence: secrets.* referenced: MAC_CERT_P12_BASE64, MAC_CERT_PASSWORD, APPLE_ID, APPLE_APP_SPECIFIC_PASSWORD, APPLE_TEAM_ID, WIN_CERT_PFX_BASE64, WIN_CERT_PASSWORD. All are env on the single "Package installer" step running `npx electron-builder --publish never`. No secrets in site.yml. No echo/curl of secrets.
- What it does: Optional code signing/notarization only.
- Why it matters: Signing secrets are exposed to the step that runs npx (electron-builder and its afterPack hook `scripts/adhoc-sign.js`, covered by B); acceptable.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D4-1: Site page
- Severity: Info
- Location: site/index.html:10-17, 193, 286-316, 396
- Evidence: One inline `<script>` (line 312). External hosts: fonts.googleapis.com, fonts.gstatic.com, api.github.com (releases/latest, GET, no credentials), links to github.com/zadescoxp/calibrain-harness and zadescoxp.github.io (the repo owner; downloads use `releases/latest/download/<file>`). `innerHTML` is fed by constants and a GitHub-sourced `size` number via `mb()`; tag_name only used as text version. No third-party scripts or analytics. Forecast ledger is labelled an illustration.
- What it does: Landing page with OS detection and download links to the project's own releases.
- Why it matters: Download links trust the repo owner's release assets (the usual trust root for installers; unsigned unless secrets set).
- Malicious? No
- Recommendation: accept; verify release asset hashes before running installers.
- Verified by: Audit-D on 2026-11-28; static only

### D5-1: Authors and committers
- Severity: Info
- Location: git history
- Evidence: 295 commits zadescoxp <zadescoxp@gmail.com>; 1 Zade <...@users.noreply.github.com> (committer GitHub, web merge); 1 Laszlo Toth <lavx@lavx.hu> (ca2e2ea, 2026-11-16, DNS-rebinding Host header check + test env isolation; reviewed diff: benign hardening, touches ctb/config.py, server.py, tests). No commit signatures (296 N, 1 E = unverifiable GitHub-web signature).
- What it does: Single-maintainer project plus one outside security contribution.
- Why it matters: Unsigned commits mean authorship is not cryptographically attributable.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D6-1: Timestamp clustering
- Severity: Low
- Location: git history
- Evidence: Range 2026-11-10 19:17 to 2026-11-23 16:55 (+0530). Largest same-second groups: 33 commits at 2026-11-13 20:24:44, 23 at 11-10 19:17:14, 19, 18, 16. (Plan noted 103 sharing one second; actual top bucket here is 33, so history looks rewritten/replayed in batches.)
- What it does: Many commits stamped in bursts, consistent with a squashed/re-imported or scripted history (e.g. commits created in bulk by tooling).
- Why it matters: Real development timeline cannot be inferred; content was still scanned per commit.
- Malicious? Unclear, likely tooling/import; no malicious content found in any burst
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D7-1: Deleted/rewritten content
- Severity: Info
- Location: commits 67d291c, a6bb294, f949540, 05fc374, c396b52
- Evidence: Only deletions: Next.js default favicon, previous logo SVGs, legacy `web/` terminal (app.js, styles.css, index.html). The legacy index.html loaded `cdn.jsdelivr.net/npm/lightweight-charts@4.2.0` (version-pinned, no SRI); now removed. `-S'eval('`, `-S'pull_request_target'`, `curl`, `wget`: no hits. `-S'base64'` hits are lockfile/docs/desktop icon & CI secret names (b862824, 0fc80cb, 452a003). `atob(`/`exec(` introduced in 64f3513 (server reexec, covered by A7) only. `git log -- .github`: only 2 commits (eaf7b2a site, 5a29877 desktop) plus later edits; no workflow was ever weakened or removed.
- What it does: n/a
- Why it matters: No hidden removed payloads.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D7-2: Network hosts over time
- Severity: Info
- Location: all history (`git log -p --all -G'https?://'`)
- Evidence: Hosts added across history: registry.npmjs.org (locks), github.com, minara.cloud, bybit hosts (api, api-demo, api-testnet, testnet, www), typesafe (api, console, docs), fonts.googleapis/gstatic, api.coingecko.com, api.alternative.me, coindesk, cointelegraph, decrypt.co, yahoo, api.github.com, 127.0.0.1/localhost, plus lockfile/doc noise (opencollective, tidelift, patreon, feross.org, eslint.org, dotenvx.com, paulmillr.com, w3.org, apple.com, pyinstaller.org, electronjs.org, img.shields.io, cdn.jsdelivr.net (removed legacy page)).
- What it does: Every non-allowlisted host is a doc link, badge, lockfile funding URL, or the removed pinned jsdelivr script. No raw IPs, no unknown API endpoints, no shortener/pastebin hosts.
- Why it matters: No exfil endpoint ever introduced and later removed.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D8-1: Secrets in history
- Severity: Info
- Location: all commits
- Evidence: Key/secret/token/password regex over `git log -p --all` (excluding env lookups) returned 0 hits. No `.env`, `.pem`, `.p12`, `id_rsa`, `.key`, executable or archive file paths ever committed. `.env.example` holds empty key values only; defaults: venue demo, trading disabled (CTB_TRADING_ENABLED=0), exploration off, symbols include HYPEUSDT, SOXLUSDT, XAUUSDT (flagged in A9, user-editable).
- What it does: n/a
- Why it matters: No leaked credentials.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

### D9-1: Large binary blobs
- Severity: Low
- Location: docs/media/calibrain-harness-demo.mp4 (8.6 MB, 9.1 MB revisions), docs/media/calibrain-harness-demo.gif (5.4 MB, 6.3 MB), terminal.jpg, icon.icns (127 KB)
- Evidence: Largest objects are demo media; `file` confirms genuine MP4, GIF 800x517, JPEG 1600x1034. No executables, archives, or opaque blobs. Not decoded or played.
- What it does: Documentation/demo media; site workflow copies the mp4 and jpg into Pages.
- Why it matters: Repo bloat only; media container contents not deeply inspected.
- Malicious? No
- Recommendation: accept (consider Git LFS or release assets)
- Verified by: Audit-D on 2026-11-28; static only

### D10-1: Vendor ties (Minara / Kairos)
- Severity: Low
- Location: ANALYSIS.md:40-43, README.md:106,159,376,555, ctb/evaluation/report.py
- Evidence: ANALYSIS.md section "Feedback for Minara"; EVAL "Export Minara report" writes a local Markdown file; Kairos default provider points at minara.cloud (an allowlisted host). No referral codes, affiliate links, or fee routing found in docs/site/CI. No prompt-injection text found in ANALYSIS.md/README/docs (searched "ignore previous", "system prompt", "you are", "assistant").
- What it does: Project is built around the Minara Kairos model and gives its vendor feedback; the report is user-generated locally.
- Why it matters: Default model provider is the vendor; a commercial alignment, not covert behaviour in this scope.
- Malicious? No
- Recommendation: accept; disclose in README
- Verified by: Audit-D on 2026-11-28; static only

### D11-1: Tags
- Severity: Info
- Location: tags v0.1.0, v0.2.0
- Evidence: Annotated tags by zadescoxp, 2026-11-23 (v0.1.0 at 14:39 +0530); unsigned. Release assets are produced by CI from the tagged tree.
- Malicious? No
- Recommendation: Sign tags; publish checksums with releases.
- Verified by: Audit-D on 2026-11-28; static only

### D-scripts/tests: scripts/ and tests/
- Severity: Info
- Location: scripts/*.py, tests/*
- Evidence: `rg 'https?://|subprocess|eval\(|exec\(|base64|os\.system'` over scripts and tests: only test assertions on bybit hosts and a loopback 127.0.0.1 test server. Test asserts mainnet `api.bybit.com` not in `venue.PRIVATE_HOSTS`. tests/conftest.py isolates env file (CTB_ENV_FILE). CI runs tests with `pip install` then `pytest` (no secrets exposed to that step).
- Malicious? No
- Recommendation: accept
- Verified by: Audit-D on 2026-11-28; static only

## Close-out
Items checked: D1-D11, plus scripts/, tests/, .env.example.
Items with no finding: D3, D4, D5, D7, D8, D10, D11 (Info/Low only).
Findings: Critical 0, High 0, Medium 3 (D1-1, D2-1, D2-2), Low 3 (D6-1, D9-1, D10-1), Info rest.
Out of scope / not done: contents of ctb/, desktop/, web-next/ (parts A-C); media files not decoded; GitHub-side settings (branch protection, secrets actually set, release assets) not visible from the repo.

## Verdict
No evidence of malicious intent in CI, site, docs, scripts, tests or history. No secrets, binaries, or exfiltration hosts were ever committed. CI hardening (token scope, SHA pinning, dependency pinning) is advised before releases. Part D: PASS with Medium hygiene fixes.
