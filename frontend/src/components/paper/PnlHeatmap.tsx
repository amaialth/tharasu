"use client";

import { useEffect, useState } from "react";
import { getPaperPnl } from "@/lib/api";
import { errorMessage } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

type Trade = { day: string; book: string; strategy: string; symbol: string; pnl: number };
type Data = { trades: Trade[]; skipped: number };
type Cell = { pnl: number; n: number; wins: number };

const BOOKS: Record<string, string> = { futures: "Futures", equity: "Stocks intraday", options: "Options", hedges: "Hedges", stocks: "Swing stocks" };
const SOURCES: Record<string, string> = { recommendation: "Recommendations", agent_watcher: "Agent watcher", manual: "Manual" };
const VIEWS = [{ id: "book", label: "Book" }, { id: "strategy", label: "Strategy" }, { id: "symbol", label: "Stock / index" }] as const;
type View = (typeof VIEWS)[number]["id"];

/** `limits`: how many of the latest columns can be shown. `steps`: fixed colour steps in rupees, larger for longer periods, so a colour means the
 *  same amount everywhere in one view. The signed number in each cell repeats what the colour says. */
const PERIODS = [
  { id: "day", label: "Day", plural: "days", limits: [10, 20, 60], steps: [1000, 5000, 10000] },
  { id: "week", label: "Week", plural: "weeks", limits: [12, 26, 52], steps: [2500, 10000, 25000] },
  { id: "month", label: "Month", plural: "months", limits: [12, 24], steps: [5000, 25000, 50000] },
  { id: "year", label: "Year", plural: "years", limits: [10], steps: [25000, 100000, 250000] },
] as const;
type PeriodId = (typeof PERIODS)[number]["id"];
const GAIN = ["bg-green-100 dark:bg-green-950", "bg-green-200 dark:bg-green-900", "bg-green-300 dark:bg-green-800", "bg-green-400 dark:bg-green-700"];
const LOSS = ["bg-red-100 dark:bg-red-950", "bg-red-200 dark:bg-red-900", "bg-red-300 dark:bg-red-800", "bg-red-400 dark:bg-red-700"];

const amount = (n: number) => `${n < 0 ? "-" : n > 0 ? "+" : ""}${Math.abs(Math.round(n)).toLocaleString("en-IN")}`;
const shade = (n: number, steps: readonly number[]) => (Math.round(n) === 0 ? "bg-muted" : (n > 0 ? GAIN : LOSS)[steps.filter((x) => Math.abs(n) >= x).length]);
const thousands = (n: number) => (n >= 100000 ? `${n / 100000} lakh` : `${n / 1000}k`);
const stepLabels = (x: readonly number[]) => [`under ${thousands(x[0])}`, `${thousands(x[0])} to ${thousands(x[1])}`, `${thousands(x[1])} to ${thousands(x[2])}`, `over ${thousands(x[2])}`];

const utc = (d: string) => new Date(`${d}T00:00:00Z`);
const format = (d: Date, options: Intl.DateTimeFormatOptions) => d.toLocaleDateString("en-IN", { ...options, timeZone: "UTC" });
const plusDays = (d: Date, n: number) => new Date(d.getTime() + n * 86_400_000);

/** The column a trading day belongs to: the day itself, its week's Monday, "2026-12" or "2026". All sort as text. */
function columnOf(day: string, period: PeriodId): string {
  if (period === "day") return day;
  if (period === "week") return plusDays(utc(day), -((utc(day).getUTCDay() + 6) % 7)).toISOString().slice(0, 10);
  return day.slice(0, period === "month" ? 7 : 4);
}

function columnLabel(key: string, period: PeriodId): string {
  if (period === "day") return format(utc(key), { day: "numeric", month: "short", weekday: "short" });
  if (period === "week") return `${format(utc(key), { day: "numeric", month: "short" })} - ${format(plusDays(utc(key), 4), { day: "numeric", month: "short" })}`;
  return period === "month" ? format(utc(`${key}-01`), { month: "short", year: "numeric" }) : key;
}

function rowName(t: Trade, view: View): string {
  const book = BOOKS[t.book] ?? t.book;
  if (view === "book") return book;
  if (view === "symbol") return t.symbol;
  if (t.book === "stocks") return `${book}: ${SOURCES[t.strategy] ?? (t.strategy || "not recorded")}`;
  // "Opening-range breakout on NIFTY, buy the nearest option (OptionsOR30)": options rules differ only by the class name at the end
  const cls = t.strategy.match(/\((\w+)\)$/)?.[1];
  const name = t.strategy.replace(/\s*\(\w+\)$/, "").replace(/ on (BANK)?NIFTY, buy the nearest option$/, "");
  const variant = cls === "OptionsOR30" ? " (30-min)" : cls === "OptionsNoise" ? " (noise band)" : "";
  return `${book}: ${name ? name + variant : "not recorded"}`;
}

function add(map: Map<string, Cell>, key: string, pnl: number) {
  const c = map.get(key) ?? { pnl: 0, n: 0, wins: 0 };
  map.set(key, { pnl: c.pnl + pnl, n: c.n + 1, wins: c.wins + (pnl > 0 ? 1 : 0) });
}

function PnlCell({ cell, label, steps, strong }: { cell?: Cell; label: string; steps: readonly number[]; strong?: boolean }) {
  if (!cell) return <td className="h-12 min-w-20 rounded text-center text-muted-foreground" aria-label={`${label}: no trades`}>·</td>;
  const detail = `${cell.n} trade${cell.n === 1 ? "" : "s"}, ${cell.wins} won`;
  return (
    <td title={`${label}: Rs ${amount(cell.pnl)}, ${detail}`} className={`h-12 min-w-20 rounded px-2 text-center text-foreground tabular-nums ${shade(cell.pnl, steps)} ${strong ? "font-semibold" : ""}`}>
      <div className="text-sm leading-tight">{amount(cell.pnl)}</div>
      <div className="text-[11px] leading-tight opacity-80">{cell.wins}/{cell.n} won</div>
    </td>
  );
}

export function PnlHeatmap() {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>("book");
  const [periodId, setPeriodId] = useState<PeriodId>("day");
  const [limit, setLimit] = useState(20);

  useEffect(() => {
    getPaperPnl().then((d) => setData(d as Data)).catch((e) => setError(errorMessage(e, "Could not load the paper trades")));
  }, []);

  if (error) return <p className="p-6 text-red-700 dark:text-red-300">{error}</p>;
  if (!data) return <p className="p-6 text-muted-foreground">Loading...</p>;

  const period = PERIODS.find((p) => p.id === periodId) ?? PERIODS[0];
  const { steps, limits } = period;
  const allKeys = [...new Set(data.trades.map((t) => columnOf(t.day, periodId)))].sort();
  const keys = allKeys.slice(-limit);
  const shown = data.trades.map((t) => ({ ...t, key: columnOf(t.day, periodId) })).filter((t) => t.key >= (keys[0] ?? ""));
  const cells = new Map<string, Cell>(), rows = new Map<string, Cell>(), columns = new Map<string, Cell>(), total = new Map<string, Cell>();
  for (const t of shown) {
    const name = rowName(t, view);
    add(cells, `${name}|${t.key}`, t.pnl);
    add(rows, name, t.pnl);
    add(columns, t.key, t.pnl);
    add(total, "all", t.pnl);
  }
  const names = [...rows.entries()].sort((a, b) => b[1].pnl - a[1].pnl).map(([name]) => name);

  return (
    <div className="p-6">
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Paper trade P&amp;L by {period.label.toLowerCase()}</CardTitle>
          <CardDescription>
            Net rupees after charges, counted when each trade closed (Indian time). Best row first. Open trades are not included.
          </CardDescription>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 pt-2">
            <div className="flex items-center gap-1" role="group" aria-label="Period">
              <span className="mr-1 text-sm text-muted-foreground">Period</span>
              {PERIODS.map((p) => (
                <Button key={p.id} size="sm" variant={periodId === p.id ? "default" : "outline"} aria-pressed={periodId === p.id}
                  onClick={() => { setPeriodId(p.id); setLimit(p.id === "day" ? 20 : p.limits[0]); }}>{p.label}</Button>
              ))}
            </div>
            <div className="flex items-center gap-1" role="group" aria-label="Rows">
              <span className="mr-1 text-sm text-muted-foreground">Rows</span>
              {VIEWS.map((v) => (
                <Button key={v.id} size="sm" variant={view === v.id ? "default" : "outline"} aria-pressed={view === v.id} onClick={() => setView(v.id)}>{v.label}</Button>
              ))}
            </div>
            {limits.length > 1 && allKeys.length > limits[0] && (
              <div className="flex items-center gap-1" role="group" aria-label={`Number of ${period.plural}`}>
                <span className="mr-1 text-sm text-muted-foreground">Latest</span>
                {limits.map((n) => (
                  <Button key={n} size="sm" variant={limit === n ? "default" : "outline"} aria-pressed={limit === n} onClick={() => setLimit(n)}>{n}</Button>
                ))}
                <span className="ml-1 text-sm text-muted-foreground">{period.plural} with trades</span>
              </div>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {names.length === 0 ? <p className="text-sm text-muted-foreground">No closed paper trades yet.</p> : (
            <>
              <div className="overflow-x-auto">
                <table className="border-separate border-spacing-0.5">
                  <thead>
                    <tr className="text-xs text-muted-foreground">
                      <th scope="col" className="sticky left-0 z-10 bg-card" />
                      {keys.map((k) => <th key={k} scope="col" className="whitespace-nowrap px-2 py-1 font-medium">{columnLabel(k, periodId)}</th>)}
                      <th scope="col" className="px-2 py-1 pl-4 font-medium">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {names.map((name) => (
                      <tr key={name}>
                        <th scope="row" className="sticky left-0 z-10 max-w-64 bg-card pr-3 text-left text-sm font-medium">{name}</th>
                        {keys.map((k) => <PnlCell key={k} cell={cells.get(`${name}|${k}`)} label={`${name}, ${columnLabel(k, periodId)}`} steps={steps} />)}
                        <PnlCell cell={rows.get(name)} label={`${name}, total`} steps={steps} strong />
                      </tr>
                    ))}
                    <tr>
                      <th scope="row" className="sticky left-0 z-10 bg-card pr-3 text-left text-sm font-semibold">All</th>
                      {keys.map((k) => <PnlCell key={k} cell={columns.get(k)} label={`All, ${columnLabel(k, periodId)}`} steps={steps} strong />)}
                      <PnlCell cell={total.get("all")} label="All, total" steps={steps} strong />
                    </tr>
                  </tbody>
                </table>
              </div>
              <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-muted-foreground">
                {[{ word: "Loss (Rs)", colors: LOSS }, { word: "Profit (Rs)", colors: GAIN }].map(({ word, colors }) => (
                  <div key={word} className="flex items-center gap-2">
                    <span>{word}</span>
                    {colors.map((c, i) => <span key={c} className="flex items-center gap-1"><span className={`inline-block h-3 w-3 rounded-sm ${c}`} />{stepLabels(steps)[i]}</span>)}
                  </div>
                ))}
              </div>
            </>
          )}
          {data.skipped > 0 && <p className="text-xs text-muted-foreground">{data.skipped} closed trade{data.skipped === 1 ? " has" : "s have"} no recorded P&amp;L and {data.skipped === 1 ? "is" : "are"} left out.</p>}
        </CardContent>
      </Card>
    </div>
  );
}
