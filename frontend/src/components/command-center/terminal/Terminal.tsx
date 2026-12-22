"use client";

/**
 * Mission control, Terminal view: a dense, light trading-terminal screen.
 *
 * Every number is one the app recorded: the intraday trade books, the shadow and live order logs, the node's status
 * snapshot and the alert log, read in one call (GET /api/intraday/terminal, backend/terminal.py) every 3 seconds.
 * Nothing is modelled for show. The price-vs-range charts build up while the page is open, from the node's last
 * quote per instrument; the Monte Carlo panel resamples the closed trades' own P&L.
 */

import { APP_NAME } from "@/lib/brand";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { getIntradayTerminal } from "@/lib/api";
import { formatIstTime } from "@/lib/ist";

// ------------------------------------------------------------------ types
type Stats = {
  closed: number; wins: number; win_rate: number | null; net_pnl: number; avg_win: number | null; avg_loss: number | null;
  profit_factor: number | null; max_drawdown: number; sharpe: number | null; sortino: number | null; days: number;
  equity: number[] | null;
};
type MonteCarlo = {
  paths: number; trades: number; steps: number[]; p5: number[]; p25: number[]; p50: number[]; p75: number[]; p95: number[];
  realised: number[]; p_positive: number; hist?: { lo: number; width: number; counts: number[] }; p_value?: number;
};
type ExecStats = { answers: number; p50_ms: number | null; p90_ms: number | null; max_ms: number | null; waiting: number;
  live_fills: number; slippage_bps: number | null };
type Signal = { book: string; instrument: string; strategy: string | null; setup: string | null; side: string; entry_ts: string;
  entry: number | null; stop: number | null; target: number | null; or_high: number | null; or_low: number | null; status: string;
  exit: number | null; reason: string | null; pnl: number | null; record: { trades: number; wins: number; net: number } };
type Book = { bids: [number, number][]; asks: [number, number][]; ts: number | null; spread: number; imbalance: number | null; micro: number | null };
type Order = {
  id: number; ts: string; book: string; kind: string; broker: string; symbol: string; side: string; qty: number; type: string;
  trigger: number | null; status: string; reason: string | null; sandbox: string | null; live: string | null;
  live_message: string | null; answer_ms: number | null;
};
type Fill = { ts: string; book: string; instrument: string; units: number; action: string; price: number | null; pnl: number | null; note: string };
type LogItem = { ts: string; kind: "entry" | "exit" | "order" | "alert"; text: string };
type Inst = { id: string; phase: string | null; hi: number | null; lo: number | null; stop: number | null; target: number | null;
  side: string; last?: number | null; signal?: string | null };
type Strategy = { name: string; kind: string; instruments: Inst[] };
type Feed = { connected: boolean; ticks: number; rate?: number; age?: number | null; instruments: number; provider?: string;
  source?: string; poll_interval?: number | null; last_error?: string | null };
type Execution = {
  modes: Record<string, string>; brokers: Record<string, string>; entry_orders_today: number; open_positions: number; realised_today: number;
  live?: { armed: Record<string, boolean>; kite_logged_in_today: boolean; killed_today: boolean;
    halt?: { reason: string } | null; last_check?: { at: string; ok: boolean | null; checked: number; error: string | null } | null };
};
type Data = {
  generated: number; stats: Stats; by_book: Record<string, Stats>; montecarlo: MonteCarlo | null;
  execution_stats?: ExecStats; signal?: Signal | null; books?: Record<string, Book>;
  open: { book: string; instrument: string; side: string; units: number; entry: number; stop: number | null; target: number | null }[];
  orders: Order[]; fills: Fill[]; log: LogItem[];
  node: { running: boolean; age: number | null; feed: Feed | null; strategies: Strategy[]; uptime: number | null; instruments_loaded: number | null };
  execution: Execution | null;
};
type Point = { t: number; p: number };

// ------------------------------------------------------------------ look
const C = { ink: "#0F172A", dim: "#64748B", faint: "#94A3B8", line: "#E2E8F0", blue: "#2563EB", teal: "#0D9488", orange: "#EA580C",
  red: "#DC2626", green: "#16A34A", purple: "#7C3AED", amber: "#D97706" };
const NAMES: Record<string, string> = {
  IndexFutORB: "Index futures ORB", EquityIntradayORB: "Equity intraday ORB", IndexOptionsORB: "Index options ORB", OptionsOR30: "Options 09:45 breakout (test)", OptionsNoise: "Options momentum (test)", StocksInPlay: "Stock volume breakout (test)",
  GapStrategy: "Gap", TrendStrategy: "Trend", VwapPullbackStrategy: "VWAP pullback", Reactor: "Stock stop / target",
};
const PHASE_TONE: Record<string, string> = { in: C.green, pending: C.amber, await_quote: C.amber, closing: C.orange, done: C.faint,
  wait: C.dim, range: C.blue };
const rs = (n: number | null | undefined, d = 0) =>
  n == null ? "-" : `${n < 0 ? "-" : ""}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d })}`;
const num = (n: number | null | undefined, d = 2) => (n == null ? "-" : n.toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d }));
const signed = (n: number | null | undefined) => (n == null ? "" : n >= 0 ? C.green : C.red);

function Panel({ title, sub, right, className = "", children }: { title: string; sub?: string; right?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section className={`flex min-h-0 flex-col border bg-white ${className}`} style={{ borderColor: C.line }}>
      <header className="flex shrink-0 items-baseline gap-2 border-b px-2 py-1" style={{ borderColor: C.line }}>
        <span className="text-[11px] font-bold tracking-[0.08em]" style={{ color: C.ink }}>{title}</span>
        {sub ? <span className="truncate text-[11px]" style={{ color: C.faint }}>{sub}</span> : null}
        <span className="ml-auto text-[11px]" style={{ color: C.dim }}>{right}</span>
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-2">{children}</div>
    </section>
  );
}

function Chip({ text, tone }: { text: string; tone: string }) {
  return <span className="rounded-sm px-1 text-[11px] font-semibold" style={{ color: tone, background: `${tone}14` }}>{text}</span>;
}

// A small line chart: any number of series on one scale, optional dashed reference lines and a shaded band.
function Lines({ series, refs = [], band, height = 70, width = 300 }: {
  series: { values: number[]; color: string; width?: number }[];
  refs?: { y: number; color: string; label?: string }[];
  band?: { lo: number[]; hi: number[]; color: string }[];
  height?: number; width?: number;
}) {
  const all = [...series.flatMap((s) => s.values), ...refs.map((r) => r.y), ...(band ?? []).flatMap((b) => [...b.lo, ...b.hi])]
    .filter((v) => Number.isFinite(v));
  if (all.length < 2) return <div className="flex items-center justify-center text-[11px]" style={{ height, color: C.faint }}>waiting for data</div>;
  const lo = Math.min(...all), hi = Math.max(...all);
  const span = hi - lo || Math.abs(hi) || 1;
  const y = (v: number) => height - 4 - ((v - lo) / span) * (height - 8);
  const len = Math.max(...series.map((s) => s.values.length), ...(band ?? []).map((b) => b.lo.length), 2);
  const x = (i: number) => (i / (len - 1)) * width;
  const path = (vs: number[]) => vs.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className="w-full" style={{ height }}>
      {(band ?? []).map((b, k) => (
        <path key={k} d={`${path(b.hi)} ${b.lo.map((v, i) => `L${x(b.lo.length - 1 - i).toFixed(1)},${y(b.lo[b.lo.length - 1 - i]).toFixed(1)}`).join(" ")} Z`}
          fill={b.color} stroke="none" />
      ))}
      {refs.map((r, k) => (
        <g key={k}>
          <line x1={0} x2={width} y1={y(r.y)} y2={y(r.y)} stroke={r.color} strokeDasharray="3 3" strokeWidth={0.8} />
          {r.label ? <text x={2} y={y(r.y) - 2} fontSize={8} fill={r.color} fontFamily="monospace">{r.label}</text> : null}
        </g>
      ))}
      {series.map((s, k) => <path key={k} d={path(s.values)} fill="none" stroke={s.color} strokeWidth={s.width ?? 1.2} vectorEffect="non-scaling-stroke" />)}
    </svg>
  );
}

// ------------------------------------------------------------------ panels
function Performance({ d }: { d: Data }) {
  const s = d.stats;
  const cells: [string, string, string?][] = [
    ["Trades", String(s.closed)], ["Win rate", s.win_rate == null ? "-" : `${s.win_rate}%`],
    ["Net P&L", rs(s.net_pnl), signed(s.net_pnl)], ["Profit factor", num(s.profit_factor)],
    ["Max DD", rs(s.max_drawdown), C.red], ["Sharpe", num(s.sharpe)], ["Sortino", num(s.sortino)], ["Days", String(s.days)],
  ];
  return (
    <Panel title="PERFORMANCE" sub="closed intraday paper trades, after fees" right={`today ${rs(d.execution?.realised_today ?? null)}`}>
      <Lines series={[{ values: s.equity ?? [], color: C.blue, width: 1.5 }]} refs={[{ y: 0, color: C.faint }]} height={64} />
      <div className="mt-1 grid grid-cols-4 gap-x-3 gap-y-0.5 text-[11px]">
        {cells.map(([k, v, tone]) => (
          <div key={k} className="flex justify-between"><span style={{ color: C.dim }}>{k}</span><span style={{ color: tone || C.ink }}>{v}</span></div>
        ))}
      </div>
      <div className="mt-1 flex gap-3 text-[11px]" style={{ color: C.dim }}>
        {Object.entries(d.by_book).map(([b, st]) => (
          <span key={b}>{b} <span style={{ color: signed(st.net_pnl) }}>{rs(st.net_pnl)}</span> · {st.closed}</span>
        ))}
      </div>
    </Panel>
  );
}

function ExecutionPanel({ d }: { d: Data }) {
  const rows = d.orders.slice(0, 9);
  const max = Math.max(500, ...rows.map((r) => r.answer_ms ?? 0));
  const tone = (st: string | null) => (st === "filled" || st === "placed" || st === "accepted" || st === "would_place" ? C.green
    : st === "rejected" || st === "error" ? C.red : st === "blocked" ? C.amber : C.faint);
  return (
    <Panel title="EXECUTION" sub="signal → order → broker answer" right={`${d.execution?.entry_orders_today ?? 0} entries today`}>
      <ExecStatsLine s={d.execution_stats} />
      {rows.length === 0 ? <div className="text-[11px]" style={{ color: C.faint }}>No order steps yet. They appear here when a book is in Shadow, Sandbox or Live.</div> : (
        <table className="w-full text-[9.5px]">
          <thead style={{ color: C.faint }}><tr className="text-left">
            <th>TIME</th><th>BOOK</th><th>STEP</th><th>SYMBOL</th><th>SIDE</th><th className="text-right">QTY</th><th className="w-[30%]">BROKER ANSWER</th><th>STATUS</th>
          </tr></thead>
          <tbody>
            {rows.map((o) => {
              const outcome = o.live ?? o.sandbox ?? o.status;
              return (
                <tr key={o.id} title={o.live_message ?? o.reason ?? undefined}>
                  <td style={{ color: C.dim }}>{formatIstTime(o.ts, { seconds: true })}</td>
                  <td>{o.book}</td>
                  <td>{o.kind.replace("_", " ").toLowerCase()}</td>
                  <td className="truncate" style={{ color: C.ink }}>{o.symbol}</td>
                  <td style={{ color: o.side === "BUY" ? C.green : C.red }}>{o.side}</td>
                  <td className="text-right">{o.qty || "-"}</td>
                  <td>
                    {o.answer_ms != null ? (
                      <div className="flex items-center gap-1">
                        <div className="h-1.5 rounded-sm" style={{ width: `${Math.max(3, (o.answer_ms / max) * 100)}%`, background: o.live ? C.blue : C.teal }} />
                        <span style={{ color: C.dim }}>{o.answer_ms} ms</span>
                      </div>
                    ) : <span style={{ color: C.faint }}>{o.status === "would_place" ? "shadow, not sent" : "-"}</span>}
                  </td>
                  <td><Chip text={(outcome ?? "").replace("_", " ")} tone={tone(outcome)} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Panel>
  );
}

function Fills({ d }: { d: Data }) {
  return (
    <Panel title="FILLS" sub="paper trades, all books" right={`${d.open.length} open`}>
      <table className="w-full text-[9.5px]">
        <thead style={{ color: C.faint }}><tr className="text-left"><th>TIME</th><th>SIDE</th><th className="text-right">QTY</th><th>INSTRUMENT</th><th className="text-right">PRICE</th><th className="text-right">P&L</th></tr></thead>
        <tbody>
          {d.fills.slice(0, 12).map((f, i) => (
            <tr key={i} title={f.note}>
              <td style={{ color: C.dim }}>{formatIstTime(f.ts)}</td>
              <td style={{ color: f.action === "BUY" ? C.green : C.red }}>{f.action}</td>
              <td className="text-right">{f.units}</td>
              <td className="max-w-[9rem] truncate" style={{ color: C.ink }}>{f.instrument}</td>
              <td className="text-right">{num(f.price)}</td>
              <td className="text-right" style={{ color: signed(f.pnl) }}>{f.pnl == null ? "" : rs(f.pnl)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function StrategyStack({ d }: { d: Data }) {
  const strategies = d.node.strategies;
  return (
    <Panel title="STRATEGY STACK" sub={`${strategies.length} strategies · opening-range rules · live values`}
      right={d.node.running ? "node live" : "node not running"}>
      {strategies.length === 0 ? <div className="text-[11px]" style={{ color: C.faint }}>The node isn&apos;t running, so there are no live strategy values.</div> : (
        <div className="grid grid-cols-1 gap-2">
          {strategies.map((s) => (
            <div key={s.name} className="border-l-2 pl-2" style={{ borderColor: C.blue }}>
              <div className="text-[11px] font-bold" style={{ color: C.blue }}>{NAMES[s.name] ?? s.name}</div>
              {s.instruments.length === 0 ? <div className="text-[11px]" style={{ color: C.faint }}>nothing watched yet</div> : (
                <table className="w-full text-[9.5px]">
                  <tbody>
                    {s.instruments.slice(0, 8).map((i) => {
                      const last = i.last ?? null;
                      const toBreak = last && i.hi && i.lo ? (last > i.hi ? 0 : last < i.lo ? 0 : Math.min(i.hi - last, last - i.lo) / last * 100) : null;
                      return (
                        <tr key={i.id}>
                          <td className="max-w-[9rem] truncate" style={{ color: C.ink }}>{i.id.replace(".NSE", "").replace(".NFO", "")}</td>
                          <td><Chip text={i.phase ?? "-"} tone={PHASE_TONE[i.phase ?? ""] ?? C.dim} /></td>
                          <td style={{ color: C.dim }}>range {num(i.lo)}–{num(i.hi)}</td>
                          <td>last <span style={{ color: C.ink }}>{num(last)}</span></td>
                          <td style={{ color: C.dim }}>{toBreak == null ? "" : toBreak === 0 ? "broken" : `${toBreak.toFixed(2)}% to break`}</td>
                          <td style={{ color: C.red }}>{i.stop ? `stop ${num(i.stop)}` : ""}</td>
                          <td style={{ color: C.green }}>{i.target ? `tgt ${num(i.target)}` : ""}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function DecisionLog({ d }: { d: Data }) {
  const tone: Record<string, string> = { entry: "#60A5FA", exit: "#FB923C", order: "#A78BFA", alert: "#F87171" };
  const feed = d.node.feed;
  const ex = d.execution;
  const live = ex?.live;
  return (
    <section className="flex min-h-0 flex-col bg-[#0B1220] text-[#CBD5E1]">
      <header className="flex shrink-0 items-baseline gap-2 border-b border-[#1E293B] px-2 py-1">
        <span className="text-[11px] font-bold tracking-[0.08em] text-white">DECISION LOG</span>
        <span className="text-[11px] text-[#64748B]">entries, exits, orders, alerts</span>
      </header>
      <div className="min-h-0 flex-1 overflow-auto px-2 py-1 text-[9.5px] leading-[1.35]">
        {d.log.length === 0 ? <div className="text-[#64748B]">Nothing yet today.</div> : d.log.map((l, i) => (
          <div key={i} className="flex gap-2">
            <span className="shrink-0 text-[#64748B]">{formatIstTime(l.ts, { seconds: true })}</span>
            <span className="shrink-0 font-semibold" style={{ color: tone[l.kind] }}>{l.kind}</span>
            <span className="min-w-0">{l.text}</span>
          </div>
        ))}
      </div>
      <div className="shrink-0 border-t border-[#1E293B] px-2 py-1 text-[9.5px]">
        <div className="text-[11px] font-bold tracking-[0.08em] text-white">SYSTEM</div>
        <div>
          feed {feed?.provider ?? "upstox"} ·{" "}
          <span style={{ color: feed?.connected ? "#4ADE80" : feed?.source === "rest_poll" ? "#FBBF24" : "#F87171" }}>
            {feed?.connected ? "streaming" : feed?.source === "rest_poll" ? `backup poll ${feed.poll_interval ?? "?"}s` : "down"}
          </span>
          {" "}· {num(feed?.rate ?? null, 1)} ticks/s · last tick {feed?.age == null ? "none" : `${Math.round(feed.age)}s ago`}
          {" "}· {d.node.instruments_loaded ?? 0} instruments
        </div>
        {feed?.last_error && !feed.connected ? <div className="truncate text-[#F87171]" title={feed.last_error}>{feed.last_error}</div> : null}
        {ex ? (
          <div>
            modes {Object.entries(ex.modes).map(([b, m]) => `${b} ${m}${live?.armed?.[b] ? " (armed)" : ""}`).join(" · ")}
            {" "}· Kite {live?.kite_logged_in_today ? "logged in" : "not logged in"}
            {live?.last_check ? ` · position check ${live.last_check.ok === true ? "ok" : live.last_check.ok === false ? "MISMATCH" : "not run"}` : ""}
          </div>
        ) : null}
        {live?.halt ? <div className="text-[#F87171]">HALTED: {live.halt.reason}</div> : null}
        {live?.killed_today ? <div className="text-[#F87171]">kill switch used today</div> : null}
      </div>
    </section>
  );
}

function ExecStatsLine({ s }: { s?: ExecStats }) {
  if (!s) return null;
  const cell = (k: string, v: string, tone?: string) => (
    <span key={k}><span style={{ color: C.faint }}>{k}</span> <span style={{ color: tone ?? C.ink }}>{v}</span></span>
  );
  return (
    <div className="mb-1 flex flex-wrap gap-x-4 border-b pb-1 text-[9.5px]" style={{ borderColor: C.line }}>
      {cell("answer p50", s.p50_ms == null ? "-" : `${s.p50_ms} ms`)}
      {cell("p90", s.p90_ms == null ? "-" : `${s.p90_ms} ms`)}
      {cell("slowest", s.max_ms == null ? "-" : `${s.max_ms} ms`)}
      {cell("in flight", String(s.waiting), s.waiting ? C.amber : undefined)}
      {cell("live vs paper fill", s.slippage_bps == null ? "no live fills" : `${s.slippage_bps > 0 ? "+" : ""}${s.slippage_bps} bps over ${s.live_fills}`,
        s.slippage_bps == null ? C.faint : s.slippage_bps > 0 ? C.red : C.green)}
    </div>
  );
}

function SignalCard({ d }: { d: Data }) {
  const s = d.signal;
  const row = (k: string, v: ReactNode, tone?: string) => (
    <div className="flex gap-2"><span className="w-14 shrink-0" style={{ color: C.faint }}>{k}</span><span className="min-w-0" style={{ color: tone ?? C.ink }}>{v}</span></div>
  );
  return (
    <Panel title="LATEST SIGNAL" sub="the newest trade a strategy took" right={s ? formatIstTime(s.entry_ts) : ""}>
      {!s ? <div className="text-[11px]" style={{ color: C.faint }}>No trades yet.</div> : (
        <div className="space-y-0.5 text-[11px]">
          {row("Market", `${s.instrument} · ${s.book}`)}
          {row("Signal", s.setup || s.strategy || "-")}
          {row("Action", `${String(s.side).toUpperCase() === "SHORT" ? "SELL" : "BUY"} at ${num(s.entry)} · stop ${num(s.stop)} · target ${num(s.target)}`)}
          {s.or_high != null && s.or_low != null ? row("Range", `${num(s.or_low)} – ${num(s.or_high)}`) : null}
          {row("Result", s.status === "closed" ? `${s.reason ?? "closed"} at ${num(s.exit)}, ${rs(s.pnl)}` : "open",
            s.status === "closed" ? signed(s.pnl) : C.amber)}
          {row("Record", `${s.record.wins}/${s.record.trades} wins · ${rs(s.record.net)}`, signed(s.record.net))}
        </div>
      )}
    </Panel>
  );
}

function OrderBook({ d }: { d: Data }) {
  const books = d.books ?? {};
  const ids = Object.keys(books);
  const watched = d.node.strategies.flatMap((s) => s.instruments.map((i) => i.signal ?? i.id));
  const fallback = watched.find((w) => books[w]) ?? ids[0] ?? "";
  const [pick, setPick] = useState<string>("");
  const id = pick && books[pick] ? pick : fallback;
  const b = id ? books[id] : undefined;
  const maxQ = b ? Math.max(1, ...b.bids.map((x) => x[1]), ...b.asks.map((x) => x[1])) : 1;
  return (
    <Panel title="ORDER BOOK" sub="top 5 levels from the feed"
      right={ids.length ? (
        <select className="max-w-[9rem] border bg-white text-[11px]" style={{ borderColor: C.line }} value={id} onChange={(e) => setPick(e.target.value)}>
          {ids.map((x) => <option key={x} value={x}>{x.replace(".NSE", "").replace(".NFO", "")}</option>)}
        </select>
      ) : null}>
      {!b ? <div className="text-[11px]" style={{ color: C.faint }}>No book yet. It fills in from the feed in market hours.</div> : (
        <div className="text-[9.5px]">
          {[...b.asks].reverse().map(([p, q], i) => (
            <div key={`a${i}`} className="relative flex justify-between px-1">
              <div className="absolute inset-y-0 right-0" style={{ width: `${(q / maxQ) * 100}%`, background: `${C.red}18` }} />
              <span className="relative" style={{ color: C.red }}>{num(p)}</span><span className="relative">{q.toLocaleString("en-IN")}</span>
            </div>
          ))}
          <div className="my-0.5 flex justify-between border-y px-1" style={{ borderColor: C.line, color: C.dim }}>
            <span>spread {num(b.spread)}</span><span>micro {num(b.micro)}</span>
          </div>
          {b.bids.map(([p, q], i) => (
            <div key={`b${i}`} className="relative flex justify-between px-1">
              <div className="absolute inset-y-0 right-0" style={{ width: `${(q / maxQ) * 100}%`, background: `${C.green}18` }} />
              <span className="relative" style={{ color: C.green }}>{num(p)}</span><span className="relative">{q.toLocaleString("en-IN")}</span>
            </div>
          ))}
          <div className="mt-1 px-1" style={{ color: C.dim }}>
            size imbalance <span style={{ color: (b.imbalance ?? 0) >= 0 ? C.green : C.red }}>{b.imbalance == null ? "-" : `${b.imbalance > 0 ? "+" : ""}${b.imbalance}`}</span>
            {b.ts ? <span> · {formatIstTime(b.ts * 1000, { seconds: true })}</span> : null}
          </div>
        </div>
      )}
    </Panel>
  );
}

function PriceVsRange({ d, hist }: { d: Data; hist: Record<string, Point[]> }) {
  const rows = d.node.strategies.flatMap((s) => s.instruments.map((i) => ({ ...i, strat: s.name })))
    .filter((i) => i.hi != null && i.lo != null).slice(0, 6);
  return (
    <Panel title="PRICE vs RANGE" sub="last price against the opening range, stop and target · builds while open">
      {rows.length === 0 ? <div className="text-[11px]" style={{ color: C.faint }}>No opening ranges yet. They form from 09:15 to 09:30 IST.</div> : (
        <div className="grid grid-cols-2 gap-2">
          {rows.map((i) => {
            const key = i.signal ?? i.id;
            const pts = hist[key] ?? [];
            return (
              <div key={`${i.strat}:${i.id}`}>
                <div className="flex justify-between text-[11px]">
                  <span className="truncate" style={{ color: C.ink }}>{key.replace(".NSE", "").replace(".NFO", "")}</span>
                  <span style={{ color: C.dim }}>{num(i.last ?? null)}</span>
                </div>
                <Lines height={56} series={[{ values: pts.map((p) => p.p), color: C.ink }]}
                  refs={[{ y: i.hi as number, color: C.blue, label: "OR high" }, { y: i.lo as number, color: C.blue, label: "OR low" },
                    ...(i.stop ? [{ y: i.stop, color: C.red, label: "stop" }] : []), ...(i.target ? [{ y: i.target, color: C.green, label: "target" }] : [])]} />
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

function EndHistogram({ mc }: { mc: MonteCarlo }) {
  const h = mc.hist;
  if (!h) return null;
  const top = Math.max(1, ...h.counts);
  const realised = mc.realised[mc.realised.length - 1];
  const at = h.width ? Math.min(h.counts.length - 1, Math.max(0, Math.floor((realised - h.lo) / h.width))) : -1;
  return (
    <div className="mt-1">
      <div className="flex h-8 items-end gap-px">
        {h.counts.map((c, i) => (
          <div key={i} className="flex-1" title={`${rs(h.lo + i * h.width)} to ${rs(h.lo + (i + 1) * h.width)}: ${c} paths`}
            style={{ height: `${(c / top) * 100}%`, background: i === at ? C.orange : h.lo + (i + 1) * h.width <= 0 ? `${C.red}66` : `${C.blue}66` }} />
        ))}
      </div>
      <div className="flex justify-between text-[8.5px]" style={{ color: C.faint }}>
        <span>{rs(h.lo)}</span><span>where the {mc.paths} paths ended</span><span>{rs(h.lo + h.counts.length * h.width)}</span>
      </div>
    </div>
  );
}

function MonteCarloPanel({ d }: { d: Data }) {
  const mc = d.montecarlo;
  return (
    <Panel title="MONTE CARLO" sub="closed trades resampled with replacement" right={mc ? `paths ${mc.paths} · P(end > 0) ${(mc.p_positive * 100).toFixed(0)}%` : ""}>
      {!mc ? <div className="text-[11px]" style={{ color: C.faint }}>Needs at least 5 closed trades.</div> : (
        <>
          <Lines height={90}
            band={[{ lo: mc.p5, hi: mc.p95, color: "#2563EB14" }, { lo: mc.p25, hi: mc.p75, color: "#2563EB2E" }]}
            series={[{ values: mc.p50, color: C.blue }, { values: mc.realised, color: C.orange, width: 1.8 }]}
            refs={[{ y: 0, color: C.faint }]} />
          {mc.hist ? <EndHistogram mc={mc} /> : null}
          <div className="mt-1 flex flex-wrap gap-3 text-[11px]" style={{ color: C.dim }}>
            {mc.p_value != null ? <span>luck p = <span style={{ color: mc.p_value < 0.05 ? C.green : C.amber }}>{mc.p_value}</span></span> : null}
            <span><span style={{ color: C.orange }}>━</span> realised {rs(mc.realised[mc.realised.length - 1])}</span>
            <span><span style={{ color: C.blue }}>━</span> median {rs(mc.p50[mc.p50.length - 1])}</span>
            <span>5–95% {rs(mc.p5[mc.p5.length - 1])} to {rs(mc.p95[mc.p95.length - 1])}</span>
            <span>{mc.trades} trades</span>
          </div>
        </>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------ screen
export function Terminal({ onScene, onDetails }: { onScene: () => void; onDetails: () => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hist, setHist] = useState<Record<string, Point[]>>({});

  const load = useCallback(() => {
    getIntradayTerminal()
      .then((raw) => {
        const d = raw as Data;
        setData(d);
        setError(null);
        const now = Date.now();
        setHist((prev) => {
          const next = { ...prev };
          for (const s of d.node.strategies) {
            for (const i of s.instruments) {
              if (i.last == null) continue;
              const key = i.signal ?? i.id;
              const arr = next[key] ? [...next[key]] : [];
              if (!arr.length || arr[arr.length - 1].p !== i.last) arr.push({ t: now, p: i.last });
              next[key] = arr.slice(-600);
            }
          }
          return next;
        });
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "couldn't load"));
  }, []);

  useEffect(() => {
    const first = setTimeout(load, 0);
    const t = setInterval(load, 3000);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, [load]);

  const armed = data?.execution?.live && Object.values(data.execution.live.armed ?? {}).some(Boolean);
  return (
    <div className="flex h-[calc(100vh-0px)] flex-col gap-1 bg-[#F1F5F9] p-1 font-mono" style={{ color: C.ink }}>
      <header className="flex shrink-0 items-center gap-3 border bg-white px-2 py-1 text-[11px]" style={{ borderColor: C.line }}>
        <span className="font-bold tracking-[0.12em]">{APP_NAME}</span>
        <span style={{ color: C.dim }}>terminal</span>
        <span style={{ color: data?.node.running ? C.green : C.red }}>● node {data?.node.running ? "live" : "not running"}</span>
        {armed ? <Chip text="LIVE ORDERS ARMED" tone={C.red} /> : <Chip text="PAPER" tone={C.teal} />}
        {error ? <span style={{ color: C.red }}>{error}</span> : null}
        <span className="ml-auto" style={{ color: C.faint }}>{data ? `updated ${formatIstTime(data.generated * 1000, { seconds: true })} IST` : "loading…"}</span>
        <button onClick={onScene} className="border px-2 py-0.5" style={{ borderColor: C.line, color: C.dim }}>scene</button>
        <button onClick={onDetails} className="border px-2 py-0.5" style={{ borderColor: C.line, color: C.dim }}>details</button>
      </header>
      {!data ? (
        <div className="flex flex-1 items-center justify-center text-[11px]" style={{ color: C.dim }}>{error ?? "loading the terminal…"}</div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-12 grid-rows-[minmax(0,1fr)_minmax(0,1.25fr)_minmax(0,1.1fr)] gap-1">
          <div className="col-span-3 min-h-0 [&>section]:h-full"><Performance d={data} /></div>
          <div className="col-span-3 min-h-0 [&>section]:h-full"><SignalCard d={data} /></div>
          <div className="col-span-6 min-h-0 [&>section]:h-full"><ExecutionPanel d={data} /></div>
          <div className="col-span-5 min-h-0 [&>section]:h-full"><StrategyStack d={data} /></div>
          <div className="col-span-3 min-h-0 [&>section]:h-full"><OrderBook d={data} /></div>
          <div className="col-span-4 min-h-0 [&>section]:h-full"><DecisionLog d={data} /></div>
          <div className="col-span-4 min-h-0 [&>section]:h-full"><PriceVsRange d={data} hist={hist} /></div>
          <div className="col-span-4 min-h-0 [&>section]:h-full"><Fills d={data} /></div>
          <div className="col-span-4 min-h-0 [&>section]:h-full"><MonteCarloPanel d={data} /></div>
        </div>
      )}
    </div>
  );
}
