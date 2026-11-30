"""F-14: server-supplied keys_url / venue_keys_url go through safeKeysUrl before they become an href.

No JS test runner exists (YAGNI), so:
  1. static checks on web-next sources;
  2. `safe_keys_url` below is a Python mirror written from web-next/lib/safe-url.ts:
       if (typeof u !== "string") return fallback;
       try { const p = new URL(u);
             return p.protocol === "https:" && !p.username && !p.password && HOSTS.includes(p.hostname) ? u : fallback; }
       catch { return fallback; }
     `_whatwg` implements the parts of the WHATWG URL parser those lines depend on (scheme, special-scheme slash
     and backslash handling, userinfo split at the last '@', port, host percent-decoding and lower-casing).
  3. if `node` is on PATH, the real function (types stripped) is run on the same table and must agree.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web-next"
SAFE_TS = WEB / "lib" / "safe-url.ts"
HOSTS = ("www.bybit.com", "testnet.bybit.com", "platform.openai.com", "console.anthropic.com", "aistudio.google.com", "console.mistral.ai")
FB = "FALLBACK"
UNDEF = object()  # stands for JS `undefined`


# ---------------------------------------------------------------- Python mirror of safe-url.ts
def _whatwg(u: str):
    """Return (protocol, username, password, hostname) like `new URL(u)`, or None where it would throw."""
    s = u.strip("".join(chr(c) for c in range(0x21)))  # leading/trailing C0 controls and space
    s = re.sub(r"[\t\n\r]", "", s)
    m = re.match(r"([A-Za-z][A-Za-z0-9+.\-]*):", s)
    if not m:
        return None  # relative reference without a base -> TypeError
    scheme = m.group(1).lower()
    rest = s[m.end():]
    if scheme not in ("http", "https", "ws", "wss", "ftp", "file"):
        return (scheme + ":", "", "", "")  # opaque/non-special: hostname irrelevant to this check
    rest = rest.replace("\\", "/")
    rest = rest.lstrip("/")  # special schemes ignore any number of leading slashes
    auth = re.split(r"[/?#]", rest, maxsplit=1)[0]
    user = pw = ""
    if "@" in auth:
        info, auth = auth.rsplit("@", 1)
        user, _, pw = info.partition(":")
    if auth.startswith("["):
        host = auth.split("]", 1)[0] + "]"
        port = auth[len(host):]
        port = port[1:] if port.startswith(":") else port
    else:
        host, _, port = auth.partition(":")
    if port and (not port.isdigit() or int(port) > 65535):
        return None
    if not host:
        return None
    host = unicodedata.normalize("NFKC", unquote(host)).lower()
    if not host.isascii():
        # IDNA: the hostname becomes xn--...; it can only match an ASCII allowlist entry if it was ASCII already
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    return (scheme + ":", user, pw, host)


def safe_keys_url(u, fallback: str) -> str:
    if not isinstance(u, str):  # typeof u !== "string"
        return fallback
    p = _whatwg(u)
    if p is None:
        return fallback
    protocol, user, pw, host = p
    return u if protocol == "https:" and not user and not pw and host in HOSTS else fallback


SELF = "SELF"
CASES = [
    # the JSDoc / FIXES.md table
    ("javascript:alert(1)", FB),
    ("JaVaScRiPt:alert(1)", FB),
    ("data:text/html,x", FB),
    ("data:text/html,<script>alert(1)</script>", FB),
    ("http://www.bybit.com/x", FB),
    ("http://www.bybit.com/app/user/api-management", FB),
    ("https://evil.com", FB),
    ("https://www.bybit.com@evil.com", FB),
    ("https://evil.com@www.bybit.com", FB),
    ("https://www.bybit.com.evil.com", FB),
    ("https://www.byb\u0456t.com", FB),
    ("", FB),
    (None, FB),
    (UNDEF, FB),
    (123, FB),
    ("/x", FB),
    ("https://testnet.bybit.com/app/user/api-management", SELF),
    ("https://www.bybit.com/app/user/api-management", SELF),
    # extra edge cases from reading the code
    ("https://:pw@www.bybit.com/x", FB),
    ("https://user:@www.bybit.com/x", FB),
    ("https://bybit.com/app", FB),
    ("https://api.bybit.com/app", FB),
    ("https://www.bybit.com./x", FB),
    ("https://www.bybit.com%2eevil.com/x", FB),
    ("//www.bybit.com/x", FB),
    ("www.bybit.com/x", FB),
    ("https:\\\\evil.com", FB),
    ("https:evil.com", FB),
    (" https://evil.com", FB),
    ("vbscript:msgbox(1)", FB),
    ("https://[::1]/", FB),
    ("https://127.0.0.1/", FB),
    (True, FB),
    ({}, FB),
    ([], FB),
    ("HTTPS://WWW.BYBIT.COM/app", SELF),
    ("https://www.bybit.com:443/app", SELF),
    ("https://www.bybit.com#@evil.com", SELF),
    ("https://www.bybit.com/?next=https://evil.com", SELF),
    ("https://www.bybit.com\\@evil.com", SELF),  # backslash ends the authority: host stays www.bybit.com
]


def _expected(u, exp):
    return u if exp == SELF else FB


def _id(c):
    u = c[0]
    return "undefined" if u is UNDEF else repr(u)[:50]


@pytest.mark.parametrize("case", CASES, ids=[_id(c) for c in CASES])
def test_python_mirror_table(case):
    u, exp = case
    arg = None if u is UNDEF else u
    assert safe_keys_url(arg, FB) == _expected(u, exp)


def test_only_bybit_https_values_are_ever_returned():
    for u, _ in CASES:
        out = safe_keys_url(None if u is UNDEF else u, FB)
        if out != FB:
            p = _whatwg(out)
            assert p and p[0] == "https:" and p[3] in HOSTS and not p[1] and not p[2]


# ---------------------------------------------------------------- the mirror tracks the real source
@pytest.fixture(scope="module")
def ts_src() -> str:
    return SAFE_TS.read_text(encoding="utf-8")


def test_safe_url_ts_shape_matches_mirror(ts_src):
    m = re.search(r"const HOSTS\s*=\s*\[([^\]]*)\]", ts_src)
    assert m
    assert tuple(re.findall(r"[\"']([^\"']+)[\"']", m.group(1))) == HOSTS
    assert re.search(r"export function safeKeysUrl\(\s*u:\s*unknown,\s*fallback:\s*string\s*\):\s*string", ts_src)
    assert re.search(r"typeof u !== [\"']string[\"']\)\s*return fallback", ts_src)
    assert "new URL(u)" in ts_src and not re.search(r"new URL\(u,", ts_src)  # no base: relative input throws
    assert re.search(r"protocol === [\"']https:[\"']", ts_src)
    assert re.search(r"!p\.username", ts_src) and re.search(r"!p\.password", ts_src)
    assert re.search(r"HOSTS\.includes\(p\.hostname\)", ts_src)
    assert re.search(r"catch\s*\{\s*return fallback;?\s*\}", ts_src)
    assert "p.host)" not in ts_src  # `host` includes the port; hostname is the right field


def test_jsdoc_table_cases_are_mirrored(ts_src):
    """Every quoted input in the safe-url.ts JSDoc table appears in CASES with the same outcome."""
    table = {c[0]: c[1] for c in CASES if isinstance(c[0], str)}
    lines = [ln for ln in ts_src.splitlines() if "->" in ln and ln.strip().startswith("*")]
    assert lines
    for ln in lines:
        left, right = ln.split("->", 1)
        quoted = re.findall(r'"([^"]*)"', left)
        want = SELF if right.strip().startswith("itself") else FB
        for q in quoted:
            assert q in table, f"JSDoc case {q!r} missing from the Python table"
            assert table[q] == want, q
        for bare in ("null", "undefined", "123"):
            if re.search(rf"(^|[\s,]){bare}([\s,]|$)", left.replace("*", " ")):
                assert want == FB


# ---------------------------------------------------------------- call sites
def _sources():
    for sub in ("components", "lib", "app"):
        d = WEB / sub
        if d.is_dir():
            for f in d.rglob("*"):
                if f.suffix in (".ts", ".tsx") and "node_modules" not in f.parts:
                    yield f


def test_keys_urls_only_appear_wrapped_in_safe_keys_url():
    hits, bad = 0, []
    for f in _sources():
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"\b\w*keys_url\b", line):
                hits += 1
                if not re.search(r"safeKeysUrl\(\s*[\w?.!]*$", line[:m.start()]):
                    bad.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
    assert hits >= 3  # two hrefs in Modals.tsx + venue_keys_url in store.ts
    assert bad == []


def test_no_unchecked_keys_url_fallback_pattern_left():
    for f in _sources():
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"keys_url\s*\|\|", text), f
        assert not re.search(r"href=\{\s*[\w?.]*keys_url", text), f


def test_modals_and_store_import_the_helper():
    modals = (WEB / "components" / "Modals.tsx").read_text(encoding="utf-8")
    store = (WEB / "lib" / "store.ts").read_text(encoding="utf-8")
    assert re.search(r'import \{\s*safeKeysUrl\s*\} from "@/lib/safe-url"', modals)
    assert re.search(r'import \{\s*safeKeysUrl\s*\} from "\./safe-url"', store)
    assert re.search(r"keysUrl:\s*safeKeysUrl\(\s*st\?\.venue_keys_url\s*,", store)


def test_hardcoded_fallbacks_and_real_backend_values_pass():
    """Hrefs render unchanged for the real backend values (ctb/broker/venue.py) and the fallbacks."""
    from ctb.broker.venue import VENUES

    for vs in VENUES.values():
        assert safe_keys_url(vs.keys_url, FB) == vs.keys_url
    for f in (WEB / "components" / "Modals.tsx", WEB / "lib" / "store.ts"):
        for fb in re.findall(r"safeKeysUrl\([^,]+,\s*\"([^\"]+)\"\)", f.read_text(encoding="utf-8")):
            assert safe_keys_url(fb, FB) == fb


# ---------------------------------------------------------------- optional: the real function under node
def test_real_function_agrees_with_mirror_under_node(tmp_path, ts_src):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not on PATH")
    js = re.sub(r"\bexport\s+", "", ts_src)
    js = re.sub(r"\(\s*u:\s*unknown,\s*fallback:\s*string\s*\):\s*string", "(u, fallback)", js)
    assert ": unknown" not in js and ": string" not in js
    js += "\nconst cases = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));\n"
    js += "process.stdout.write(JSON.stringify(cases.map((c) => safeKeysUrl(c.v, 'FALLBACK'))));\n"
    script = tmp_path / "safe_url_check.js"
    script.write_text(js, encoding="utf-8")
    data = tmp_path / "cases.json"
    data.write_text(json.dumps([{} if u is UNDEF else {"v": u} for u, _ in CASES]), encoding="utf-8")
    r = subprocess.run([node, str(script), str(data)], capture_output=True, text=True, timeout=60, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout)
    for (u, exp), out in zip(CASES, got):
        assert out == _expected(u, exp), (u, out)
