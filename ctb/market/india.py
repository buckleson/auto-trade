"""Indian stocks (NSE) and indices: prices and charts only, from Yahoo's public chart endpoint (no key).

Only symbols from the fixed list below ever reach the URL, so no user text is used to build a request.
"""

from __future__ import annotations

import asyncio
import json
import math
import logging
import time
from typing import Any
from urllib.parse import quote

import aiohttp

log = logging.getLogger("ctb.market.india")

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
MAX_BODY = 2 * 1024 * 1024
CACHE_S = 60
TIMEOUT = aiohttp.ClientTimeout(total=10)
UA = {"User-Agent": "Mozilla/5.0 (compatible; auto-trade/0.1)"}

# symbol -> (display name, Yahoo ticker)
SYMBOLS: dict[str, tuple[str, str]] = {
    "NIFTY 50": ("Nifty 50 index", "^NSEI"),
    "SENSEX": ("BSE Sensex index", "^BSESN"),
    "RELIANCE": ("Reliance Industries", "RELIANCE.NS"),
    "TCS": ("Tata Consultancy Services", "TCS.NS"),
    "HDFCBANK": ("HDFC Bank", "HDFCBANK.NS"),
    "INFY": ("Infosys", "INFY.NS"),
    "ICICIBANK": ("ICICI Bank", "ICICIBANK.NS"),
    "HINDUNILVR": ("Hindustan Unilever", "HINDUNILVR.NS"),
    "ITC": ("ITC", "ITC.NS"),
    "SBIN": ("State Bank of India", "SBIN.NS"),
    "BHARTIARTL": ("Bharti Airtel", "BHARTIARTL.NS"),
    "KOTAKBANK": ("Kotak Mahindra Bank", "KOTAKBANK.NS"),
    "LT": ("Larsen & Toubro", "LT.NS"),
    "AXISBANK": ("Axis Bank", "AXISBANK.NS"),
    "ASIANPAINT": ("Asian Paints", "ASIANPAINT.NS"),
    "MARUTI": ("Maruti Suzuki", "MARUTI.NS"),
    "SUNPHARMA": ("Sun Pharma", "SUNPHARMA.NS"),
    "TITAN": ("Titan Company", "TITAN.NS"),
    "BAJFINANCE": ("Bajaj Finance", "BAJFINANCE.NS"),
    "WIPRO": ("Wipro", "WIPRO.NS"),
    "HCLTECH": ("HCL Technologies", "HCLTECH.NS"),
    "ULTRACEMCO": ("UltraTech Cement", "ULTRACEMCO.NS"),
    "NTPC": ("NTPC", "NTPC.NS"),
    "POWERGRID": ("Power Grid", "POWERGRID.NS"),
    "TATAMOTORS": ("Tata Motors", "TATAMOTORS.NS"),
    "TATASTEEL": ("Tata Steel", "TATASTEEL.NS"),
    "ONGC": ("ONGC", "ONGC.NS"),
    "NESTLEIND": ("Nestle India", "NESTLEIND.NS"),
}

# tf -> (Yahoo interval, Yahoo range)
TFS: dict[str, tuple[str, str]] = {"5": ("5m", "5d"), "15": ("15m", "5d"), "60": ("60m", "1mo"), "D": ("1d", "1y")}


def _num(v: Any) -> float | None:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


class IndiaFeed:
    def __init__(self, session: aiohttp.ClientSession):
        self.session = session
        self._cache: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}  # last good reply per request

    async def _fetch(self, symbol: str, interval: str, rng: str) -> dict[str, Any]:
        """One Yahoo chart result. 60 s cache; on failure the last good reply is returned (stale) if there is one."""
        key = (symbol, interval, rng)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < CACHE_S:
            return hit[1]
        try:
            res = await self._get(SYMBOLS[symbol][1], interval, rng)
        except Exception as exc:  # noqa: BLE001
            log.warning("india %s: %s", symbol, exc)
            if hit:
                return hit[1]
            raise
        self._cache[key] = (time.time(), res)
        return res

    async def _get(self, ticker: str, interval: str, rng: str) -> dict[str, Any]:
        url = f"{YAHOO_CHART}{quote(ticker, safe='')}?range={rng}&interval={interval}"
        async with self.session.get(url, headers=UA, timeout=TIMEOUT, allow_redirects=False) as r:
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status}")
            buf = bytearray()
            it = getattr(r.content, "iter_chunked", None)  # test doubles expose only read()
            if it is None:
                buf += await r.content.read(MAX_BODY + 1)
            else:
                async for chunk in it(65536):
                    buf += chunk
                    if len(buf) > MAX_BODY:
                        raise RuntimeError("response too large")
            if len(buf) > MAX_BODY:
                raise RuntimeError("response too large")
            body = bytes(buf)
        res = json.loads(body)["chart"]["result"][0]
        if not isinstance(res, dict) or not isinstance(res.get("meta"), dict):
            raise RuntimeError("unexpected reply")
        return res

    @staticmethod
    def _market_state(meta: dict[str, Any]) -> str:
        try:
            reg = meta["currentTradingPeriod"]["regular"]
            return "open" if reg["start"] <= time.time() < reg["end"] else "closed"
        except Exception:  # noqa: BLE001
            return "unknown"

    async def quotes(self) -> list[dict[str, Any]]:
        sem = asyncio.Semaphore(6)

        async def one(sym: str) -> dict[str, Any] | None:
            async with sem:
                try:
                    meta = (await self._fetch(sym, "1d", "1d"))["meta"]
                    last = _num(meta.get("regularMarketPrice"))
                    prev = _num(meta.get("previousClose")) or _num(meta.get("chartPreviousClose"))
                    if last is None:
                        return None
                    return {"symbol": sym, "name": SYMBOLS[sym][0], "last": last, "prev_close": prev,
                            "change_pct": _num(round(100 * (last / prev - 1), 2)) if prev else None,
                            "ts": int(_num(meta.get("regularMarketTime")) or 0), "market_state": self._market_state(meta)}
                except Exception:  # noqa: BLE001  one failure never breaks the others
                    return None
        return [q for q in await asyncio.gather(*(one(s) for s in SYMBOLS)) if q]

    async def candles(self, symbol: str, tf: str) -> dict[str, Any]:
        """Raises KeyError for a symbol/tf outside the fixed lists, other errors when Yahoo fails with nothing cached."""
        if symbol not in SYMBOLS or tf not in TFS:
            raise KeyError(symbol if symbol not in SYMBOLS else tf)
        res = await self._fetch(symbol, *TFS[tf])
        ts = res.get("timestamp") or []
        q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        bars = []
        for i, t in enumerate(ts):
            try:
                o, h, lo, c = (_num(q[k][i]) for k in ("open", "high", "low", "close"))
            except (KeyError, IndexError, TypeError):
                continue
            vol = q.get("volume") or []
            v = _num(vol[i]) if i < len(vol) else None
            if None in (o, h, lo, c) or not isinstance(t, int) or isinstance(t, bool):
                continue
            bars.append({"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": v or 0})
        return {"symbol": symbol, "tf": tf, "bars": bars, "market_state": self._market_state(res["meta"])}
