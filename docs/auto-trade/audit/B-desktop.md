# Audit B: desktop/ (Electron shell, build scripts, installer config)

Scope read in full: desktop/src/main.js, src/splash.html, package.json, scripts/{build-backend.mjs,adhoc-sign.js,smoke-backend.mjs,make-icons.js}, build/entitlements.mac.plist, backend/entry.py, .gitignore. package-lock.json checked only per B6. Static only; nothing executed.

Overall picture: no preload script, no ipcMain, no auto-updater, no remote content, no network calls from the main process other than http://127.0.0.1 health polling. No exfiltration or remote-code channel found.

### B1-1: No auto-update or remote code channel
- Severity: Info
- Location: desktop/package.json:15-18; whole of desktop/
- Evidence: `rg -i 'autoUpdater|electron-updater|update|publish|feed'` hits only `--publish never` (x4), `backgroundThrottling` comment, `page-title-updated`. No electron-updater dependency (devDependencies: electron 45.4.1, electron-builder 26.18.0, both exact-pinned).
- What it does: nothing fetches or installs code at runtime.
- Why it matters: expected result confirmed.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-B on 2026-11-28; static only

### B2-1: Electron hardening is correct; main window is a plain http://127.0.0.1 origin
- Severity: Info
- Location: desktop/src/main.js:243-275, 277-282, 294-309, 349-358
- Evidence: `webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, ... }`; `setWindowOpenHandler -> openExternal + deny`; `will-navigate` blocks non-app URLs; `setPermissionRequestHandler -> cb(false)`; no preload, no ipcMain, no `remote`; `executeJavaScript` input is built only with JSON.stringify of title/msg/log and a boolean; splash renders via textContent.
- What it does: only 127.0.0.1:<port> may render in the window; external http(s) links go to the system browser; the legacy custom URL scheme links (only from splash.html) map to a fixed action whitelist (restart/logs/quit).
- Why it matters: renderer compromise cannot reach Node. the legacy custom URL scheme can be triggered by any page navigating the window, but is limited to restart engine / open log folder / quit.
- Malicious? No
- Recommendation: accept. Optional: restrict the legacy custom URL scheme handling to when `splashShown` is true.
- Verified by: Audit-B on 2026-11-28; static only

### B2-2: Residual hardening gaps (no CSP on main window from shell side, no permission-check handler, DevTools enabled)
- Severity: Low
- Location: desktop/src/main.js:353, 330; desktop/src/splash.html:5
- Evidence: `session.defaultSession.setPermissionRequestHandler(...)` only (no `setPermissionCheckHandler`); View menu includes `{ role: "toggleDevTools" }`; no `webRequest` filter or CSP injected for the app origin; `will-navigate` does not cover `will-redirect`/`will-frame-navigate` for subframes; `openExternal` forwards any http(s) URL from the page. Splash CSP is tight (`default-src 'none'`, inline script/style only; inline is needed for its own script, no remote origins).
- What it does: the app page's CSP depends entirely on headers from the local backend (Audit-A / C scope).
- Why it matters: if the web UI ever had an XSS, the sandbox still limits impact, but the page could call the local API, which holds the keys and can place demo orders.
- Malicious? No, ordinary hardening gaps.
- Recommendation: set a CSP header on the backend UI responses; add `setPermissionCheckHandler`; consider disabling DevTools in packaged builds; accept the rest.
- Verified by: Audit-B on 2026-11-28; static only

### B3-1: Backend env filtering is a one-way deny of CTB_/BYBIT_/KAIROS_/TYPESAFE_/PYTHON*, all other parent env passes through
- Severity: Low
- Location: desktop/src/main.js:110-118
- Evidence: `if (!/^(CTB_|BYBIT_|KAIROS_|TYPESAFE_|PYTHON)/.test(k)) env[k] = v;` then overrides CTB_HOME/HOST/PORT/UI_DIR/SUPERVISED.
- What it does: strips the project's own vars so shell exports cannot override the app's .env, but forwards every other variable (e.g. cloud credentials, proxy vars, HTTPS_PROXY) to the frozen backend.
- Why it matters: the backend is local, first-party code, and no network sink for unrelated env was seen in this scope; but least privilege would pass an allowlist. Proxy vars can redirect backend traffic if set by an attacker with env control (already local compromise).
- Malicious? No
- Recommendation: pass an allowlist (PATH, HOME, TEMP, SYSTEMROOT, locale, proxy vars deliberately); accept otherwise.
- Verified by: Audit-B on 2026-11-28; static only

### B3-2: Backend stdout/stderr persisted verbatim to a log and shown in splash
- Severity: Low
- Location: desktop/src/main.js:96-108, 303
- Evidence: `fs.createWriteStream(LOG_FILE, { flags: "a", mode: 0o600 })`; dir created `mode: 0o700`; `onOutput` writes all child output; 5 MB rotation to `backend.log.1` (rename keeps old mode). Last 25 lines go to the splash on failure.
- What it does: whatever the backend prints, including any key material if ctb logs it (see Audit-A A4), lands in the log. Modes are Unix-only (ignored on Windows, where %APPDATA% ACLs apply). `fs.mkdirSync(..., {mode})` does not tighten an already existing dir.
- Why it matters: local-user read only; the shell adds no secrets itself.
- Malicious? No
- Recommendation: accept; confirm in A4 that no secrets are printed; `chmod` the dir/log after creation.
- Verified by: Audit-B on 2026-11-28; static only

### B3-3: Backend port is predictable and API is reachable by any local process
- Severity: Low
- Location: desktop/src/main.js:19, 62-85, 147-161
- Evidence: preferred port 18800; `portFree` check then spawn (TOCTOU); `waitHealthy` requires `h.app === the old app id && h.pid === b.child.pid`.
- What it does: binds 127.0.0.1 only. The PID check prevents the shell from adopting an impostor server. Any local process or webpage (DNS rebinding / CSRF to localhost) could still talk to the API, which is the Audit-A A12 question (host-check middleware).
- Why it matters: a loopback API controlling trading and keys; mitigation lives in ctb/server.py.
- Malicious? No
- Recommendation: accept here; see A12. Consider a per-launch random token passed via env and required by the backend.
- Verified by: Audit-B on 2026-11-28; static only

### B3-4: Dev mode runs an arbitrary interpreter from CTB_PYTHON
- Severity: Info
- Location: desktop/src/main.js:47-50
- Evidence: `process.env.CTB_PYTHON || <repo>/.venv/bin/python`, only when `!app.isPackaged`.
- What it does: `npm start` spawns that binary with `-m ctb.server` and cwd = repo root.
- Why it matters: only developer-controlled env; packaged builds ignore it.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-B on 2026-11-28; static only

### B4-1: Backend build installs unpinned, unhashed packages (and upgrades pip)
- Severity: Medium
- Location: desktop/scripts/build-backend.mjs:26-27
- Evidence:
  `run(vpy, ["-m", "pip", "install", "--quiet", "--upgrade", "pip"]);`
  `run(vpy, ["-m", "pip", "install", "--quiet", "aiohttp>=3.10", "pyinstaller>=6.10"]);`
- What it does: the shipped ctb-backend binary freezes whatever latest aiohttp (plus its transitive deps) and PyInstaller PyPI serves at build time. No lock, no `--require-hashes`.
- Why it matters: a PyPI compromise or typosquat-in-transitive-dep would end up as an unreviewed signed-ish binary on users' machines, running with their trading keys. Also builds are not reproducible. Names are correct (no typosquat spelling).
- Malicious? No, standard supply-chain weakness.
- Recommendation: pin exact versions with hashes (pip-compile --generate-hashes), pin pip; also install ctb's own requirements from a hashed lock.
- Verified by: Audit-B on 2026-11-28; static only

### B4-2: Other build hooks are benign
- Severity: Info
- Location: desktop/scripts/adhoc-sign.js; make-icons.js; smoke-backend.mjs; package.json scripts
- Evidence: adhoc-sign runs `codesign --force --deep --sign - --entitlements <plist> <app>` only on darwin without CSC_LINK/CSC_NAME; `build:ui` runs `npm --prefix ../web-next ci && build` (Audit-C scope); make-icons loads local icon.svg into an offscreen window and writes icons; smoke test spawns the local frozen binary on a temp dir with 127.0.0.1 fetches only. All use execFileSync with fixed argv, no shell, no network targets, no downloads. `.gitignore` excludes dist/backend-dist/.build-venv.
- What it does: expected build behaviour. Ad-hoc signing means macOS builds are not notarized and users must bypass Gatekeeper (a trust-model weakness, not a code issue).
- Why it matters: users cannot verify publisher identity on macOS/Windows without a real signature.
- Malicious? No
- Recommendation: accept; publish SHA-256 checksums with releases; obtain Developer ID/Authenticode certs for release.
- Verified by: Audit-B on 2026-11-28; static only

### B5-1: Broad macOS entitlements
- Severity: Medium
- Location: desktop/build/entitlements.mac.plist:6-9; package.json:60-62
- Evidence: `allow-jit`, `allow-unsigned-executable-memory`, `disable-library-validation` all true, applied to the whole app and inherited by all children (`entitlementsInherit`) under hardenedRuntime.
- What it does: allows loading unsigned dylibs and writable+executable memory in the app and the frozen Python backend. allow-jit is needed for V8. The other two are claimed necessary for PyInstaller; this is commonly required for PyInstaller bundles (its libpython and extensions are not signed with the same team ID), though allow-unsigned-executable-memory is often not needed.
- Why it matters: weakens hardened runtime; a local attacker able to drop a dylib in the app's library search path could inject code into the process holding keys. Combined with ad-hoc signing, there is little integrity protection anyway.
- Malicious? No, justified in comments, but broader than ideal.
- Recommendation: try removing allow-unsigned-executable-memory; sign the backend with the same Developer ID so disable-library-validation can go; use a separate, narrower entitlements file for the backend binary.
- Verified by: Audit-B on 2026-11-28; static only

### B6-1: Lockfile integrity
- Severity: Info
- Location: desktop/package-lock.json
- Evidence: `rg -o '"resolved": "https?://[^/]+' | uniq -c` -> `283 "resolved": "https://registry.npmjs.org"`; 283 resolved vs 283 integrity entries; no git+/github:/file:/link: specs. `hasInstallScript: true` only on electron-winstaller 5.4.0 (known, devDependency, Windows packaging). Electron (exact 45.4.1) downloads its binary via @electron/get at install (postinstall from GitHub releases, checksum-verified by @electron/get); electron-builder also downloads helper tools (nsis, winCodeSign, appimage) from GitHub at build time. Direct deps are exact-pinned (no carets).
- What it does: standard toolchain. Downloaded build tools are not covered by the lockfile.
- Why it matters: build-time binary downloads are a trust dependency on GitHub-hosted electron / electron-userland artifacts.
- Malicious? No
- Recommendation: accept; build in CI with network egress logging; verify electron checksums (default).
- Verified by: Audit-B on 2026-11-28; static only

### B7-1: No bundled binary blobs in the repo
- Severity: Info
- Location: desktop/build/, desktop/backend/
- Evidence: `find desktop -type f -size +200k` (excluding node_modules) returns nothing. `file`: icon.png PNG 1024x1024, icon.ico ICO of PNGs, icon.icns Apple icon (127 KB), entitlements.mac.plist XML. No executables, no .node/.dll/.so. The Python backend is built from source at package time; there is no prebuilt ctb-backend in the repo.
- What it does: n/a
- Why it matters: nothing opaque to review in desktop/ (note: the released installers from CI are binary and unreviewable against source without reproducible builds; see B4-1).
- Malicious? No
- Recommendation: accept
- Verified by: Audit-B on 2026-11-28; static only

## Close-out
- Items checked: B1, B2, B3, B4, B5, B6, B7.
- Items with no finding (Info only): B1, B6, B7. B2, B3, B4, B5 have weakness-level findings only.
- Counts: Critical 0, High 0, Medium 3 (B4-1, B5-1, plus none else) -> exactly 2 Medium; Low 4 (B2-2, B3-1, B3-2, B3-3); Info 5 (B1-1, B2-1, B3-4, B4-2, B6-1, B7-1 = 6).
- Corrected totals: Critical 0, High 0, Medium 2, Low 4, Info 6.
- Out of scope / not reviewed: the contents of desktop/node_modules (not present), ctb/server.py local API protection (A12), web-next served CSP (C), CI release workflow signing (D), package-lock transitive package contents.

## Verdict
No evidence of malicious behaviour in desktop/. The shell is a conventionally hardened Electron wrapper with no updater, no preload/IPC, no remote content, and fixed-argv process execution. Fix before release: unpinned/unhashed pip build deps (B4-1) and narrow the macOS entitlements / real code signing (B5-1). PASS with Medium conditions; no Critical/High blockers from this partition.
