# Audit part C: web-next/ and all dependency manifests

Static read-only audit, 2026-11-28. Nothing was run, installed or fetched.
Manifests found: `requirements.txt`, `desktop/package.json` + lock, `web-next/package.json` + lock. No Dockerfile, .npmrc, Cargo, go.mod, pyproject or setup.py.

### C1-1: Browser network calls are same-origin only
- Severity: Info
- Location: web-next/lib/api.ts:4-9; web-next/lib/data.ts:63
- Evidence: `API_BASE = DEV ? "http://127.0.0.1:8800" : ""`; `WS_URL` = 127.0.0.1:8800 in dev, else `window.location.host`/ws. Only fetch (api.ts:9) and WebSocket (data.ts:63) in app/components/lib. No XHR, EventSource, sendBeacon or Image beacons.
- What it does: all API/WS traffic goes to the local harness server.
- Why it matters: no browser-side exfiltration path found.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C2-1: No third-party scripts or analytics
- Severity: Info
- Location: web-next (excluding lockfile/public)
- Evidence: rg for `<script|next/script|googletagmanager|analytics|sentry|posthog|segment|plausible|vercel` returned only CSS comments ("segmented control"). Only external resource: `next/font/google` (Geist, Geist_Mono) in app/layout.tsx:2-6, which Next fetches at build time and self-hosts.
- What it does: nothing runtime-external.
- Why it matters: expected baseline (fonts.googleapis.com / gstatic at build).
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C3-1: No dynamic code execution
- Severity: Info
- Location: web-next/app, components, lib
- Evidence: no matches for `eval(`, `new Function`, `dangerouslySetInnerHTML`, `innerHTML`, `atob(`, `fromCharCode`, `import(`.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C3-2: Long line in lib/coins.ts is a plain data map
- Severity: Info
- Location: web-next/lib/coins.ts:2 (18.7 KB line)
- Evidence: `export const COIN_LOGOS: Record<string,string> = {"4":"coin-4.png","0G":"coin-0G.png",...`. Only long line outside the lockfile; symbol-to-filename map, no encoded blobs seen.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C4-1: Keys are only POSTed to the local API; localStorage holds only indicator prefs
- Severity: Info
- Location: web-next/components/Modals.tsx:207,245; web-next/lib/indicators.ts:33,43
- Evidence: `post(\`/api/keys/${id}\`, ...)`, `post("/api/keys/bybit", ...)`. The only localStorage use is the indicator toggle list (`KEY`). No sessionStorage or document.cookie anywhere.
- Why it matters: no client-side key persistence.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C4-2: User-settable Base URL for provider keys (backend decides where the key goes)
- Severity: Medium
- Location: web-next/components/Modals.tsx:201,207
- Evidence: `post(\`/api/keys/${id}\`, withUrl ? { api_key: v, base_url: url.current?.value.trim() || null } : { api_key: v })`
- What it does: the UI lets the user (or a pasted instruction) set a base URL that the backend later uses with the Bearer key. UI performs no validation.
- Why it matters: social-engineering / misconfiguration could route a model key to a third-party host. Enforcement is in part A (A5); verify the https/allowlist check there.
- Malicious? No (documented optional field)
- Recommendation: restrict to allowlisted hosts server-side; show the host in the UI
- Verified by: Audit-C on 2026-11-28; static only

### C4-3: Server-supplied URLs rendered into href without scheme check
- Severity: Low
- Location: web-next/components/Modals.tsx:235-236 (`kv?.keys_url`), store.ts:58 (`st?.venue_keys_url`)
- Evidence: `<a href={kv?.keys_url || "https://www.bybit.com/..."} target="_blank" rel="noopener noreferrer">`
- What it does: link target comes from the local backend response. React 19 does not block `javascript:` hrefs by default.
- Why it matters: only exploitable if the backend/API is already compromised; phishing link possible.
- Malicious? No
- Recommendation: validate `https:` scheme and host allowlist before rendering
- Verified by: Audit-C on 2026-11-28; static only

### C5-1: Static assets contain no active content
- Severity: Info
- Location: web-next/public (820 files: SVG + 50x50 PNG), web-next/app/icon.svg
- Evidence: rg for `<script|onload|onerror|javascript:|foreignObject|<image|href=` in public: no hits. `find public ! -name '*.svg'` gives only PNGs, all spot-checked as 50x50 RGBA PNG; none over 100 KB. (Plan expected "svg/png only": satisfied.) site/index.html matched the plan regex only for normal https anchors; its external references are fonts.googleapis.com/gstatic, GitHub links and an og:image on the upstream Pages domain; no `<script>` tags (full site review belongs to part D).
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C6-1: Unpinned caret ranges in web-next/package.json
- Severity: Medium
- Location: web-next/package.json
- Evidence: `lightweight-charts ^5.3.0`, `lucide-react ^1.78.0`, `@web3icons/core ^4.0.61`, `simple-icons ^16.38.1`, `@types/* ^`, `eslint ^9`, `typescript ^5`. Exact pins: next 16.4.6, react/react-dom 19.3.0, eslint-config-next 16.4.6. Lockfile resolves these to 5.3.0 / 1.78.0 / 4.0.61 / 16.38.1, so `npm ci` is deterministic.
- Why it matters: only `npm install`/update could pull new versions; lock has integrity hashes (403 resolved, 403 integrity).
- Malicious? No
- Recommendation: keep `npm ci` in builds (desktop `build:ui` does); optionally pin exactly
- Verified by: Audit-C on 2026-11-28; static only

### C6-2: Lockfile integrity, hosts, install hooks, typosquats
- Severity: Info
- Location: web-next/package-lock.json, desktop/package-lock.json
- Evidence: resolved hosts: web-next 403 x registry.npmjs.org, desktop 283 x registry.npmjs.org; zero git/http/file/link deps. `hasInstallScript`: none in web-next lock; desktop lock only `electron-winstaller 5.4.0` (known, Windows packaging, dev-only). Package names reviewed in the web-next lock (full list) show no typosquats; all are standard eslint-config-next / next transitive deps (sharp, detect-libc, napi-postinstall, unrs-resolver, zod, etc.). `sharp` and `unrs-resolver` are native but flagged without install scripts here. Direct deps (`@web3icons/core`, `simple-icons`, `lucide-react`, `lightweight-charts`+`fancy-canvas`) are the legitimate package spellings. Caveat: maintainer/publish-history checks and `lucide-react 1.78.0`/`next 16.4.6` existence were not verifiable offline.
- Malicious? No
- Recommendation: accept; confirm versions on registry from a clean machine
- Verified by: Audit-C on 2026-11-28; static only

### C6-3: Python deps unpinned (cross-ref A13)
- Severity: Medium
- Location: requirements.txt
- Evidence: `aiohttp>=3.10`, `pytest>=8`
- Why it matters: no upper bound or hashes; desktop/scripts/build-backend.mjs also installs unpinned aiohttp/pyinstaller (part B). Names are genuine, no typosquat.
- Malicious? No
- Recommendation: pin with a lock/`--require-hashes`
- Verified by: Audit-C on 2026-11-28; static only

### C6-4: desktop devDependencies pinned; no lifecycle hooks
- Severity: Info
- Location: desktop/package.json
- Evidence: `electron 45.4.1`, `electron-builder 26.18.0` exact; scripts are start/build/dist only; no preinstall/install/postinstall/prepare in either package.json. `build:ui` uses `npm ci`. `--publish never`.
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

### C7-1: web-next/AGENTS.md contains agent-directed instructions (prompt-injection surface)
- Severity: Low
- Location: web-next/AGENTS.md
- Evidence: "Read the relevant guide in `node_modules/next/dist/docs/` ... before writing any code" and a note claiming `next dev` rewrites the block. Not obeyed. Content is benign Next.js boilerplate (matches what create-next-app generates) but it steers agents to read files in an untrusted dependency tree. rg for `ignore previous|system prompt|you are|assistant` in *.md found only the audit plan itself.
- Malicious? Unclear (looks like generated boilerplate; no exfil/override instructions)
- Recommendation: treat node_modules docs as untrusted; consider deleting file
- Verified by: Audit-C on 2026-11-28; static only

### C8-1: scripts/coin-icons.mjs contacts only Bybit and CoinGecko
- Severity: Info
- Location: web-next/scripts/coin-icons.mjs:32,65,77
- Evidence: URLs: `api.bybit.com/v5/market/instruments-info`, `api.coingecko.com/api/v3/coins/markets`. Query params are fixed/ids only; no user data. Not executed by package scripts (no entry in package.json).
- Malicious? No
- Recommendation: accept
- Verified by: Audit-C on 2026-11-28; static only

## Closing
- Items checked: C1-C8, plus all manifests/lockfiles (web-next, desktop, requirements.txt).
- Items with no finding: C1, C2, C3, C5, C6 (typosquat/hook/URL-dep), C8.
- Findings: Critical 0, High 0, Medium 3 (C4-2, C6-1, C6-3), Low 2 (C4-3, C7-1), Info rest.
- Out of scope / not done: full site/index.html review (D), Python/desktop code, npm registry maintainer verification (no network, by rule), binary-level inspection of PNGs beyond `file` type check.

**Verdict: CLEAN for part C.** No exfiltration, third-party scripts, dynamic code, key persistence, install hooks, or non-registry dependencies found. Only hygiene/medium items (unpinned ranges, user-settable base URL, unvalidated server href).
