"use client";

/** The terminal's smaller panels: open positions, order book, results and activity. */

import { useState } from "react";
import { cn } from "@/lib/utils";
import { formatIstDateTime, formatIstTime } from "@/lib/ist";
import { Panel, PanelBody, PanelNote } from "@/components/kit/Panel";
import { RollingNumber } from "@/components/kit/RollingNumber";
import { Segmented } from "@/components/kit/Segmented";
import {
  isShort, pnlTone, price, rupees, shortName,
  type Book, type LogItem, type MonteCarlo, type Order, type Position, type Stats, type Trade,
} from "@/components/command-center/terminal/types";

const TH = "px-3 py-2 font-medium first:pl-4 last:pr-4";
const TD = "px-3 py-2 first:pl-4 last:pr-4";

/** Where the price is between the stop and the target, with the entry marked. */
function Progress({ p }: { p: Position }) {
  if (p.stop == null || p.target == null || p.mark == null) return <span className="text-muted-foreground">no fixed target</span>;
  const at = (v: number) => Math.min(100, Math.max(0, ((v - p.stop!) / (p.target! - p.stop!)) * 100));
  const good = isShort(p.side) ? p.mark <= p.entry : p.mark >= p.entry;
  const [a, b] = [at(p.entry), at(p.mark)].sort((x, y) => x - y);
  return (
    <span role="img" aria-label={`Stop ${price(p.stop)}, price ${price(p.mark)}, target ${price(p.target)}`} className="flex min-w-56 items-center gap-2 text-xs">
      <span className="text-loss">{price(p.stop)}</span>
      <span className="relative h-1.5 flex-1 rounded-full bg-muted">
        <span className={cn("absolute inset-y-0 transition-all duration-500", good ? "bg-gain" : "bg-loss")} style={{ left: `${a}%`, width: `${b - a}%` }} />
        <span className="absolute -inset-y-0.5 w-px bg-muted-foreground" style={{ left: `${at(p.entry)}%` }} />
        <span className="absolute -top-1 h-3.5 w-1 -translate-x-1/2 rounded-full bg-foreground transition-[left] duration-500" style={{ left: `${at(p.mark)}%` }} />
      </span>
      <span className="text-gain">{price(p.target)}</span>
    </span>
  );
}

export function OpenTrades({ positions, live, onFocus }: { positions: Position[]; live: boolean; onFocus: (id: string) => void }) {
  if (!positions.length) return null;
  const total = positions.reduce((s, p) => s + (p.unrealized ?? 0), 0);
  return (
    <Panel title="Open positions" aside={<>{!live && <span className="text-caution">prices are stale</span>}<strong className={cn("text-base", pnlTone(total))}><RollingNumber value={rupees(total, true)} /></strong> before fees</>}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-muted-foreground"><tr><th className={TH}>Instrument</th><th className={TH}>Side</th><th className={cn(TH, "text-right")}>Entry</th><th className={cn(TH, "text-right")}>Now</th><th className={TH}>Stop to target</th><th className={cn(TH, "text-right")}>P&amp;L</th></tr></thead>
          <tbody>
            {positions.map((p) => (
              <tr key={p.id} className="border-t">
                <td className={TD}><button type="button" className="font-semibold hover:underline" onClick={() => onFocus(p.instrument)}>{shortName(p.instrument)}</button></td>
                <td className={TD}>{isShort(p.side) ? "Short" : "Long"} {p.units}</td>
                <td className={cn(TD, "text-right")}>{price(p.entry)}</td>
                <td className={cn(TD, "text-right font-semibold")}>{price(p.mark)}</td>
                <td className={TD}><Progress p={p} /></td>
                <td className={cn(TD, "text-right font-semibold", pnlTone(p.unrealized))}><RollingNumber value={rupees(p.unrealized, true)} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function Depth({ rows, max, tone }: { rows: [number, number][]; max: number; tone: "gain" | "loss" }) {
  return rows.map(([p, q], i) => (
    <div key={i} className="relative flex justify-between px-4 py-0.5">
      <span aria-hidden className={cn("absolute inset-y-0.5 right-0 transition-[width] duration-500", tone === "gain" ? "bg-gain/12" : "bg-loss/12")} style={{ width: `${(q / max) * 100}%` }} />
      <span className={cn("relative", tone === "gain" ? "text-gain" : "text-loss")}>{price(p)}</span>
      <span className="relative">{q.toLocaleString("en-IN")}</span>
    </div>
  ));
}

export function OrderBook({ books, focus, onFocus }: { books: Record<string, Book>; focus: string; onFocus: (id: string) => void }) {
  const b = books[focus];
  const others = Object.keys(books).slice(0, 6);
  if (!b) {
    return (
      <Panel title="Order book">
        <PanelBody className="space-y-3 text-sm text-muted-foreground">
          <p>{others.length ? `The feed isn't sending buy and sell orders for ${shortName(focus)} now. It has them for:` : "Buy and sell orders fill in from the live feed in market hours."}</p>
          <div className="flex flex-wrap gap-2">
            {others.map((o) => <button key={o} type="button" onClick={() => onFocus(o)} className="rounded-md border px-2.5 py-1 font-medium text-foreground hover:bg-accent">{shortName(o)}</button>)}
          </div>
        </PanelBody>
      </Panel>
    );
  }
  const max = Math.max(1, ...b.bids.map((x) => x[1]), ...b.asks.map((x) => x[1]));
  const buy = b.imbalance == null ? null : Math.round(((b.imbalance + 1) / 2) * 100);
  return (
    <Panel title="Order book" aside={b.ts ? formatIstTime(b.ts * 1000, { seconds: true }) : null}>
      <div className="pb-3 text-sm">
        <div className="flex justify-between px-4 pb-1 text-muted-foreground"><span>Price</span><span>Quantity</span></div>
        <Depth rows={[...b.asks].reverse()} max={max} tone="loss" />
        <div className="my-1 flex justify-between border-y px-4 py-1 text-muted-foreground"><span>Gap between buyers and sellers</span><span>{price(b.spread)}</span></div>
        <Depth rows={b.bids} max={max} tone="gain" />
      </div>
      {buy != null && (
        <PanelNote>
          <div className="mb-1 flex justify-between"><span className="text-gain">Buyers {buy}%</span><span className="text-loss">Sellers {100 - buy}%</span></div>
          <div className="flex h-1.5 overflow-hidden rounded-full" aria-hidden><span className="bg-gain transition-[width] duration-500" style={{ width: `${buy}%` }} /><span className="flex-1 bg-loss" /></div>
        </PanelNote>
      )}
    </Panel>
  );
}

const CW = 600;
const CH = 180;

export function Results({ stats, mc, all }: { stats: Stats; mc: MonteCarlo | null; all: boolean }) {
  const [view, setView] = useState<"curve" | "luck">("curve");
  const luck = view === "luck" && all;
  const curve = [0, ...(stats.equity ?? [])];
  const bands = luck && mc ? [mc.p5, mc.p95, mc.realised] : [curve];
  const flat = [0, ...bands.flat()];
  const lo = Math.min(...flat);
  const hi = Math.max(...flat);
  const y = (v: number) => 6 + (1 - (v - lo) / (hi - lo || 1)) * (CH - 12);
  const path = (vs: number[]) => vs.map((v, i) => `${i ? "L" : "M"}${((i / Math.max(1, vs.length - 1)) * CW).toFixed(1)} ${y(v).toFixed(1)}`).join("");
  const area = (a: number[], b: number[]) => `${path(a)}${path([...b]).split(/(?=[ML])/).reverse().map((s) => `L${s.slice(1)}`).join("")}Z`;
  const lucky = mc ? Math.round((mc.p_value ?? 0) * 100) : 0;
  return (
    <Panel title="Results so far" aside={all && mc ? <Segmented label="Results view" value={view} onChange={setView} options={[{ value: "curve", label: "Profit and loss" }, { value: "luck", label: "Skill or luck" }]} /> : null}>
      <PanelBody>
        {stats.closed < 2 ? <p className="text-sm text-muted-foreground">The curve starts after two closed trades.</p> : (
          <div className="relative">
            <svg viewBox={`0 0 ${CW} ${CH}`} preserveAspectRatio="none" className="h-44 w-full" role="img"
              aria-label={luck && mc ? `Range of outcomes from ${rupees(mc.p5.at(-1))} to ${rupees(mc.p95.at(-1))}, actual ${rupees(mc.realised.at(-1))}` : `Total after each closed trade, now ${rupees(stats.net_pnl)}`}>
              {luck && mc && <><path d={area(mc.p95, mc.p5)} className="fill-primary/12" /><path d={area(mc.p75, mc.p25)} className="fill-primary/20" /></>}
              <line x1="0" x2={CW} y1={y(0)} y2={y(0)} className="stroke-muted-foreground" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
              <path key={luck ? "luck" : `curve-${stats.closed}`} d={path(luck && mc ? mc.realised : curve)} fill="none" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" className={cn("wipe-in stroke-current", stats.net_pnl >= 0 ? "text-gain" : "text-loss")} />
            </svg>
            <span className="absolute top-0 left-0 bg-card/80 px-1 text-xs text-muted-foreground">{rupees(hi, true)}</span>
            <span className="absolute bottom-0 left-0 bg-card/80 px-1 text-xs text-muted-foreground">{rupees(lo, true)}</span>
          </div>
        )}
      </PanelBody>
      <PanelNote>
        {luck && mc
          ? `If these rules had no edge at all, luck alone would do this well or better about ${lucky} times in 100. ${lucky < 5 ? "That hints at a real edge." : "So these trades don't show an edge."} The shading is where ${mc.paths} reshuffles of the same trades ended up.`
          : `${stats.closed} closed trades over ${stats.days} days, after estimated fees. ${stats.avg_win != null && stats.avg_loss != null ? `The average win was ${rupees(stats.avg_win)}, the average loss ${rupees(Math.abs(stats.avg_loss))}.` : ""}`}
      </PanelNote>
    </Panel>
  );
}

const LOG_TONE = { entry: "text-primary", exit: "text-foreground", order: "text-caution", alert: "text-loss" };
const REASON: Record<string, string> = { squareoff: "end of day", stop: "stop hit", target: "target hit" };

export function Activity({ trades, orders, log, focus, onFocus, className }: {
  trades: Trade[]; orders: Order[]; log: LogItem[]; focus: string; onFocus: (id: string) => void; className?: string;
}) {
  const [view, setView] = useState<"trades" | "log" | "orders">("trades");
  const [kind, setKind] = useState<"all" | LogItem["kind"]>("all");
  const lines = log.filter((l) => kind === "all" || l.kind === kind);
  const options = [{ value: "trades" as const, label: "Trades" }, { value: "log" as const, label: "Log" }, ...(orders.length ? [{ value: "orders" as const, label: "Order tests" }] : [])];
  return (
    <Panel title="Activity" className={cn("flex flex-col", className)} aside={<Segmented label="Activity view" value={view} onChange={setView} options={options} />}>
      <div className="min-h-0 flex-1 overflow-auto max-lg:max-h-[26rem]">
        {view === "trades" && (trades.length === 0 ? <p className="px-4 pb-4 text-sm text-muted-foreground">No trades yet. They appear here as the strategies take them.</p> : (
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 bg-card text-left text-muted-foreground"><tr><th className={TH}>Opened</th><th className={TH}>Instrument</th><th className={cn(TH, "max-sm:hidden")}>Side</th><th className={cn(TH, "text-right max-sm:hidden")}>In</th><th className={cn(TH, "text-right max-sm:hidden")}>Out</th><th className={cn(TH, "max-sm:hidden")}>Why it ended</th><th className={cn(TH, "text-right")}>P&amp;L</th></tr></thead>
            <tbody>
              {trades.map((t) => (
                <tr key={t.id} className={cn("border-t", t.instrument === focus && "bg-accent")}>
                  <td className={cn(TD, "whitespace-nowrap text-muted-foreground")}>{formatIstDateTime(t.entry_ts)}</td>
                  <td className={TD}><button type="button" title={t.setup ?? undefined} className="font-semibold hover:underline" onClick={() => onFocus(t.instrument)}>{shortName(t.instrument)}</button></td>
                  <td className={cn(TD, "whitespace-nowrap max-sm:hidden")}>{isShort(t.side) ? "Short" : "Long"} {t.units}</td>
                  <td className={cn(TD, "text-right max-sm:hidden")}>{price(t.entry)}</td>
                  <td className={cn(TD, "text-right max-sm:hidden")}>{price(t.exit)}</td>
                  <td className={cn(TD, "whitespace-nowrap max-sm:hidden")}>{t.status === "open" ? <span className="text-caution">still open</span> : REASON[t.reason ?? ""] ?? t.reason?.replaceAll("_", " ") ?? "closed"}</td>
                  <td className={cn(TD, "text-right font-semibold", pnlTone(t.pnl))}>{t.status === "open" ? <span className="font-normal text-caution sm:hidden">open</span> : rupees(t.pnl, true)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
        {view === "log" && (
          <>
            <div className="flex flex-wrap gap-1.5 px-4 pb-2">
              {(["all", "entry", "exit", "order", "alert"] as const).map((k) => (
                <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)} className={cn("rounded-md border px-2.5 py-0.5 text-sm", kind === k ? "border-primary font-semibold text-primary" : "text-muted-foreground hover:text-foreground")}>
                  {{ all: "Everything", entry: "Entries", exit: "Exits", order: "Orders", alert: "Alerts" }[k]}
                </button>
              ))}
            </div>
            {lines.length === 0 ? <p className="px-4 pb-4 text-sm text-muted-foreground">Nothing of this kind lately.</p> : (
              <ul className="text-sm">
                {lines.map((l, i) => (
                  <li key={`${l.ts}-${i}`} className="grid grid-cols-[8.5rem_3rem_minmax(0,1fr)] gap-2 border-t px-4 py-1.5 max-sm:grid-cols-[auto_1fr]">
                    <span className="whitespace-nowrap text-muted-foreground">{formatIstDateTime(l.ts)}</span>
                    <span className={cn("font-semibold", LOG_TONE[l.kind])}>{l.kind}</span>
                    <span className="max-sm:col-span-2">{l.text}</span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {view === "orders" && (
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-card text-left text-muted-foreground"><tr><th className={TH}>Time</th><th className={TH}>Symbol</th><th className={TH}>Step</th><th className={TH}>Side</th><th className={TH}>Result</th><th className={cn(TH, "text-right")}>Answer time</th></tr></thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id} className="border-t" title={o.reason ?? undefined}>
                  <td className={cn(TD, "whitespace-nowrap text-muted-foreground")}>{formatIstTime(o.ts, { seconds: true })}</td><td className={cn(TD, "font-semibold")}>{o.symbol}</td>
                  <td className={TD}>{o.kind.replaceAll("_", " ").toLowerCase()}</td><td className={TD}>{o.side.toLowerCase()} {o.qty || ""}</td>
                  <td className={TD}>{(o.sandbox ?? o.status).replaceAll("_", " ")}</td><td className={cn(TD, "text-right")}>{o.answer_ms == null ? "not sent" : `${o.answer_ms} ms`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Panel>
  );
}
