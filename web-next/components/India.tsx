"use client";
import { useEffect, useRef, useState } from "react";
import { CandlestickSeries, createChart, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { api } from "@/lib/api";
import { cssVar } from "@/lib/format";
import { Ph, Seg } from "./ui";

type Quote = { symbol: string; name: string; last: number; prev_close: number | null; change_pct: number | null; ts: number; market_state?: string };
type Candles = { bars: { time: number; open: number; high: number; low: number; close: number }[]; market_state?: string };

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const TFS = [["5", "5m"], ["15", "15m"], ["60", "1h"], ["D", "1D"]] as const;

/** Indian stocks (NSE): prices and charts only. Orders and signals stay on crypto. */
export function India() {
  const [quotes, setQuotes] = useState<Quote[] | null>(null);
  const [err, setErr] = useState("");
  const [sym, setSym] = useState("NIFTY 50");
  const [tf, setTf] = useState("D");
  const [cerr, setCerr] = useState("");
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);

  useEffect(() => {
    let live = true;
    const load = () => api<Quote[]>("/api/in/quotes").then((q) => { if (live) { setQuotes(q); setErr(""); } })
      .catch((e) => { if (live) setErr(e.message || "failed to load"); });
    load();
    const id = setInterval(() => { if (!document.hidden) load(); }, 60_000);
    return () => { live = false; clearInterval(id); };
  }, []);

  useEffect(() => {
    const ch = createChart(host.current!, {
      autoSize: true,
      layout: { background: { color: "transparent" }, textColor: cssVar("--muted"), fontFamily: cssVar("--mono"), fontSize: 11 },
      grid: { vertLines: { color: "rgba(255,255,255,.035)" }, horzLines: { color: "rgba(255,255,255,.035)" } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: "rgba(255,255,255,.07)" },
      rightPriceScale: { borderColor: "rgba(255,255,255,.07)" },
    });
    series.current = ch.addSeries(CandlestickSeries, { upColor: "#22c55e", downColor: "#ef4444", borderVisible: false, wickUpColor: "#22c55e", wickDownColor: "#ef4444" });
    chart.current = ch;
    return () => { ch.remove(); chart.current = series.current = null; };
  }, []);

  useEffect(() => {
    let live = true;
    api<Candles>(`/api/in/candles?symbol=${encodeURIComponent(sym)}&tf=${tf}`).then((c) => {
      if (!live || !series.current) return;
      series.current.setData((c.bars || []).map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
      chart.current?.timeScale().fitContent();
      setCerr(c.bars?.length ? "" : "No candles for this range.");
    }).catch((e) => { if (live) { series.current?.setData([]); setCerr(e.message || "failed to load"); } });
    return () => { live = false; };
  }, [sym, tf]);

  const state = quotes?.find((q) => q.market_state)?.market_state;
  return (
    <main className="view on">
      <div className="grid-mon" style={{ gridTemplateColumns: "minmax(390px, 1fr) minmax(0, 1.6fr)", gridTemplateAreas: '"mon chart"' }}>
        <section className="pnl a-mon">
          <Ph code="MON" right={state ? `NSE ${state}` : undefined}>Indian stocks</Ph>
          <div className="pb tight scroll">
            {err && !quotes ? <div className="empty">Indian market data is unavailable: {err}</div>
              : !quotes ? <div className="empty">Loading…</div>
              : !quotes.length ? <div className="empty">No quotes available right now.</div>
              : (
                <table className="t">
                  <thead><tr><th>Symbol</th><th>Name</th><th className="r">Last</th><th className="r">Change</th></tr></thead>
                  <tbody>
                    {quotes.map((q) => (
                      <tr key={q.symbol} className={`click${q.symbol === sym ? " sel" : ""}`} onClick={() => setSym(q.symbol)}>
                        <td className="sym">{q.symbol}</td>
                        <td className="muted">{q.name}</td>
                        <td className="r">{q.symbol === "NIFTY 50" || q.symbol === "SENSEX" ? q.last.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : inr.format(q.last)}</td>
                        <td className={`r ${q.change_pct == null ? "muted" : q.change_pct >= 0 ? "up" : "dn"}`}>
                          {q.change_pct == null ? "—" : `${q.change_pct >= 0 ? "+" : ""}${q.change_pct.toFixed(2)}%`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
          </div>
          <div className="empty" style={{ padding: "10px 14px", textAlign: "left" }}>Indian stocks: prices only, delayed up to 15 min. Trading stays on crypto demo.</div>
        </section>
        <section className="pnl a-chart">
          <Ph code="MON" right={<Seg label="Chart timeframe" value={tf} onChange={setTf} options={TFS.map(([v, label]) => ({ v, label }))} />}>{sym}</Ph>
          <div className="pb" style={{ position: "relative" }}>
            <div ref={host} style={{ position: "absolute", inset: 0 }} />
            {cerr && <div className="empty" style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>{cerr}</div>}
          </div>
        </section>
      </div>
    </main>
  );
}
