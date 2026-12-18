"use client";

import { useEffect, useState } from "react";
import { getIntradayLive } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

type Inst = { id: string; phase: string | null; hi: number | null; lo: number | null; stop: number | null; target: number | null; side: string };
type Snap = {
  ts: number; uptime: number; instruments_loaded: number;
  feed: { connected: boolean; ticks: number; rate: number; age: number | null; instruments: number; reconnects: number; last_error?: string | null; last_error_status?: number | null; source?: string; poll_interval?: number | null; provider?: string };
  strategies: { name: string; kind: string; instruments: Inst[] }[];
  accounts: { venue: string; balance: number | null; free: number | null; unrealized: number }[];
  positions: { id: string; side: string; qty: number; entry: number; unrealized: number }[];
  orders: { id: string; side: string; type: string; qty: number; status: string }[];
  counts: { orders_total: number; positions_total: number };
};
type Live = { running: boolean; age?: number; snapshot: Snap | null };

const rs = (n: number | null | undefined) => (n == null ? "-" : `Rs ${Math.round(n).toLocaleString("en-IN")}`);
const NAMES: Record<string, string> = { IndexFutORB: "Index futures ORB", EquityIntradayORB: "Equity intraday ORB", IndexOptionsORB: "Index options ORB (Nifty, Bank Nifty)", OptionsOR30: "Options 09:45 breakout (paper test)", OptionsNoise: "Options momentum (paper test)", StocksInPlay: "Stock volume breakout (paper test)" };
const nice = (n: string) => NAMES[n] ?? n;
// A node started before the status fix sends Nautilus's integer PositionSide ("2", "3").
const SIDE: Record<string, string> = { "1": "FLAT", "2": "LONG", "3": "SHORT" };
const sideLabel = (s: string) => SIDE[s] ?? s;
const PHASE: Record<string, string> = { wait: "Waiting for range", pending: "Order sent", in: "In a trade", closing: "Closing", done: "Done for today", await_quote: "Waiting for option quote" };

function Dot({ ok, warn }: { ok: boolean; warn?: boolean }) {
  return <span className={`inline-block h-2.5 w-2.5 rounded-full ${ok ? (warn ? "bg-yellow-500" : "bg-green-500") : "bg-red-500"}`} />;
}
function Box({ title, sub, ok = true, warn, children }: { title: string; sub?: string; ok?: boolean; warn?: boolean; children?: React.ReactNode }) {
  return (
    <div className="rounded-md border border-border p-3 min-w-[170px] flex-1 text-sm">
      <div className="flex items-center gap-2 font-semibold"><Dot ok={ok} warn={warn} />{title}</div>
      {sub && <div className="text-xs text-muted-foreground mt-0.5">{sub}</div>}
      {children && <div className="mt-2 text-xs space-y-0.5">{children}</div>}
    </div>
  );
}
const Arrow = () => <div className="text-muted-foreground self-center px-1 select-none">&rarr;</div>;

export function LivePipeline() {
  const [live, setLive] = useState<Live | null>(null);
  useEffect(() => {
    const load = () => getIntradayLive().then((d) => setLive(d as Live)).catch(() => setLive({ running: false, snapshot: null }));
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  if (!live) return <p className="p-6 text-muted-foreground">Loading...</p>;
  const s = live.snapshot;
  if (!live.running || !s)
    return (
      <div className="p-6 space-y-2">
        <p className="font-semibold"><Dot ok={false} /> The Nautilus node is not running.</p>
        <p className="text-sm text-muted-foreground">{s ? `Last update ${Math.round(live.age ?? 0)} s ago.` : "No status file yet."} It restarts automatically; if this persists, check ~/.tradingagents/logs/reactor.log.</p>
      </div>
    );
  const feedOk = s.feed.connected;
  const quiet = (s.feed.age ?? 999) > 60;
  const acct = (v: string) => s.accounts.find((a) => a.venue === v);
  return (
    <div className="p-6 space-y-5">
      <p className="text-sm text-muted-foreground">
        Live view of the Nautilus trading node (updates every 3 s). Orders go only to simulated venues. Outside market hours (09:15 to 15:30 IST) prices stand still, so a quiet feed is normal.
      </p>

      <div className="flex flex-wrap gap-2 items-stretch">
        <Box title={`${s.feed.provider === "kite" ? "Kite" : s.feed.provider === "groww" ? "Groww" : "Upstox"} feed`} sub="Data client (websocket)" ok={feedOk} warn={quiet}>
          <div>{feedOk ? "Connected" : "Disconnected"}, {s.feed.instruments} instruments</div>
          <div>{s.feed.ticks.toLocaleString()} ticks, {s.feed.rate}/s</div>
          <div>Last tick {s.feed.age == null ? "none yet" : `${Math.round(s.feed.age)} s ago`}</div>
          {!feedOk && s.feed.source === "rest_poll" && (
            <div className="mt-1 text-xs text-amber-600 dark:text-amber-400">
              Backup: polling Upstox quotes every {s.feed.poll_interval ?? "?"} s until the feed connects
            </div>
          )}
          {!feedOk && s.feed.last_error && (
            <div className="mt-1 max-w-xs text-xs text-red-600 dark:text-red-400">{s.feed.last_error}</div>
          )}
        </Box>
        <Arrow />
        <Box title="Data engine and cache" sub="Message bus" ok>
          <div>{s.instruments_loaded.toLocaleString()} instruments loaded</div>
          <div>Up {Math.floor(s.uptime / 60)} min</div>
        </Box>
        <Arrow />
        <div className="flex flex-col gap-2 flex-[2] min-w-[220px]">
          {s.strategies.map((st) => {
            const active = st.instruments.filter((i) => i.phase === "in").length;
            return (
              <Box key={st.name} title={nice(st.name)} sub={`${st.instruments.length} instruments`} ok>
                <div>{active} in a trade</div>
              </Box>
            );
          })}
          <Box title="Reactor" sub="Stop and target alerts on your stock paper trades" ok />
        </div>
        <Arrow />
        <Box title="Risk and execution" sub="Order checks, then simulated fills" ok>
          <div>{s.counts.orders_total} orders so far</div>
          <div>{s.orders.length} open</div>
        </Box>
        <Arrow />
        <div className="flex flex-col gap-2 flex-1 min-w-[190px]">
          {["NFO", "NSE"].map((v) => (
            <Box key={v} title={`Sandbox ${v}`} sub={v === "NFO" ? "Futures and options" : "Equity"} ok>
              <div>Balance {rs(acct(v)?.balance)}</div>
              <div>Free {rs(acct(v)?.free)}</div>
              <div>Open P&L {rs(acct(v)?.unrealized)}</div>
            </Box>
          ))}
        </div>
      </div>

      <Card>
        <CardHeader className="pb-2"><CardTitle className="text-lg">Open positions and orders</CardTitle></CardHeader>
        <CardContent className="text-sm space-y-1">
          {s.positions.length === 0 && s.orders.length === 0 && <p className="text-muted-foreground">None right now.</p>}
          {s.positions.map((p) => <p key={p.id}>{sideLabel(p.side)} {p.qty} {p.id} at {p.entry}, open P&L {rs(p.unrealized)}</p>)}
          {s.orders.map((o, i) => <p key={i} className="text-muted-foreground">{o.status} {o.type} {o.side} {o.qty} {o.id}</p>)}
        </CardContent>
      </Card>

      {s.strategies.map((st) => (
        <Card key={st.name}>
          <CardHeader className="pb-2"><CardTitle className="text-lg">{nice(st.name)}: state per instrument</CardTitle></CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-muted-foreground"><th className="pr-4">Instrument</th><th className="pr-4">State</th><th className="pr-4">Range high</th><th className="pr-4">Range low</th><th className="pr-4">Stop</th><th>Target</th></tr></thead>
              <tbody>
                {st.instruments.map((i) => (
                  <tr key={i.id} className="border-t border-border">
                    <td className="pr-4">{i.id}</td><td className="pr-4">{PHASE[i.phase ?? ""] ?? i.phase}</td>
                    <td className="pr-4">{i.hi ?? "-"}</td><td className="pr-4">{i.lo ?? "-"}</td><td className="pr-4">{i.stop ?? "-"}</td><td>{i.target ?? "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
