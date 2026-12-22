"use client";

/**
 * Mission control, Terminal view: the intraday paper desk on one screen.
 *
 * Every number is one the app recorded, read every 3 seconds from GET /api/intraday/terminal (backend/terminal.py) and
 * /positions. One instrument is in focus at a time: choosing it in any list moves the chart and the order book to it.
 * A stock's chart uses today's 5-minute prices. Futures and options have no free history, so theirs builds while the page is open.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minimize2 } from "lucide-react";
import { getChartData, getIntradayPositions, getIntradayTerminal } from "@/lib/api";
import { cn } from "@/lib/utils";
import { formatIstTime, istClock, parseUtc } from "@/lib/ist";
import { useNow } from "@/lib/useNow";
import { Button } from "@/components/ui/button";
import { Panel, PanelBody, PanelNote, SkeletonRows } from "@/components/kit/Panel";
import { RollingNumber } from "@/components/kit/RollingNumber";
import { Segmented } from "@/components/kit/Segmented";
import { StatStrip, type Stat } from "@/components/kit/StatStrip";
import { FocusChart, type ChartLevel, type Mark } from "@/components/command-center/terminal/FocusChart";
import { Activity, OpenTrades, OrderBook, Results } from "@/components/command-center/terminal/Panels";
import { Watching } from "@/components/command-center/terminal/Watching";
import {
  isShort, pnlTone, price, rupees, shortName, strategyName,
  type BookFilter, type Point, type Positions, type TerminalData, type Trade,
} from "@/components/command-center/terminal/types";

const BOOKS: { value: BookFilter; label: string }[] = [
  { value: "all", label: "All" }, { value: "futures", label: "Futures" }, { value: "equity", label: "Stocks" }, { value: "options", label: "Options" },
];
const OPEN = 9 * 60 + 15;
const CLOSE = 15 * 60 + 30;
const FIVE_MIN = 300_000;
const istDay = (t: number | string) => new Date(parseUtc(t).getTime() + 5.5 * 3_600_000).toISOString().slice(0, 10);

type Bars = { id: string; points: Point[]; failed: boolean };

/** Today's 5-minute closes for a stock. Nothing is fetched for futures and options. */
function useDayPrices(id: string): Bars | null {
  const [bars, setBars] = useState<Bars | null>(null);
  useEffect(() => {
    if (!id.endsWith(".NSE")) return;
    let on = true;
    const load = () =>
      getChartData(`${id.slice(0, -4)}.NS`, "1d", "5m")
        .then((raw) => {
          const rows = (raw as { data?: { time: string; close: number }[] }).data ?? [];
          if (on) setBars({ id, points: rows.map((r) => ({ t: Date.parse(r.time) + FIVE_MIN, p: r.close })), failed: rows.length === 0 });
        })
        .catch(() => { if (on) setBars({ id, points: [], failed: true }); });
    load();
    const timer = setInterval(load, FIVE_MIN);
    return () => { on = false; clearInterval(timer); };
  }, [id]);
  return bars?.id === id ? bars : null;
}

function Session({ data }: { data: TerminalData }) {
  const now = useNow();
  if (!now) return null;
  const { hour, minute, weekday } = istClock(now);
  const m = hour * 60 + minute;
  const feed = data.node.feed;
  const inHours = weekday > 0 && weekday < 6 && m >= OPEN && m < CLOSE;
  const quiet = feed?.age != null && feed.age > 60;
  const text = !data.node.running ? "The trading node isn't running, so prices and setups are not updating."
    : inHours && !quiet ? `Prices are streaming from ${feed?.provider === "kite" ? "Kite" : feed?.provider === "groww" ? "Groww" : "Upstox"}, ${Math.round(feed?.rate ?? 0)} a second.`
      : inHours ? `No price for ${Math.round((feed?.age ?? 0) / 60)} minutes. ${feed?.last_error ?? "It may be a market holiday, or the feed may be down."}`
        : `Outside market hours. These are the last session's prices${feed?.last_tick ? `, up to ${formatIstTime(feed.last_tick * 1000)}` : ""}.`;
  return (
    <p className="flex items-center gap-2 text-sm text-muted-foreground">
      <span aria-hidden className={cn("size-2 shrink-0 rounded-full", !data.node.running || (inHours && quiet) ? "bg-loss" : inHours ? "bg-gain" : "bg-muted-foreground")} />
      {text}
    </p>
  );
}

export function Terminal({ onScene, onDetails }: { onScene: () => void; onDetails: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<TerminalData | null>(null);
  const [open, setOpen] = useState<Positions | null>(null);
  const [error, setError] = useState(false);
  const [hist, setHist] = useState<Record<string, Point[]>>({});
  const [book, setBook] = useState<BookFilter>("all");
  const [pick, setPick] = useState<{ id: string; strat?: string } | null>(null);
  const [full, setFull] = useState(false);

  const load = useCallback(() => {
    getIntradayPositions().then((p) => setOpen(p as Positions)).catch(() => {});
    getIntradayTerminal()
      .then((raw) => {
        const d = raw as TerminalData;
        setData(d);
        setError(false);
        const t = d.generated * 1000;
        setHist((prev) => {
          const next = { ...prev };
          for (const s of d.node.strategies) for (const i of s.instruments) {
            const key = i.signal ?? i.id;
            const seen = next[key];
            if (i.last != null && seen?.at(-1)?.p !== i.last) next[key] = [...(seen ?? []), { t, p: i.last }].slice(-1500);
          }
          return next;
        });
      })
      .catch(() => setError(true));
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 3000);
    const onFull = () => setFull(document.fullscreenElement === root.current);
    document.addEventListener("fullscreenchange", onFull);
    return () => { clearInterval(timer); document.removeEventListener("fullscreenchange", onFull); };
  }, [load]);

  const trades = useMemo(() => (data?.trades ?? []).filter((t) => book === "all" || t.book === book), [data, book]);
  const positions = (open?.positions ?? []).filter((p) => book === "all" || p.book === book || p.book === "hedges");
  const watched = data?.node.strategies.flatMap((s) => s.instruments.map((i) => ({ ...i, key: i.signal ?? i.id, strat: s.name }))) ?? [];
  const focus = pick?.id ?? positions[0]?.instrument ?? trades[0]?.instrument ?? watched[0]?.key ?? "";
  const bars = useDayPrices(focus);

  const header = (
    <div className="flex flex-wrap items-center gap-3">
      <h2 className="text-xl font-bold font-stretch-[112%]">Terminal</h2>
      <span className="rounded-md bg-primary/10 px-2 py-0.5 text-sm font-semibold text-primary">Paper trading</span>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        <Segmented label="Book" value={book} onChange={setBook} options={BOOKS} />
        <Button size="sm" variant="outline" onClick={() => (full ? document.exitFullscreen() : root.current?.requestFullscreen())?.catch(() => {})}>
          {full ? <Minimize2 /> : <Maximize2 />}{full ? "Exit full screen" : "Full screen"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onScene}>Scene</Button>
        <Button size="sm" variant="ghost" onClick={onDetails}>Details</Button>
      </div>
    </div>
  );
  const shell = "space-y-4 overflow-y-auto bg-background p-4 md:p-6";
  if (!data) {
    return <div ref={root} className={shell}>{header}{error ? <p className="text-sm text-loss">Couldn&apos;t reach the app&apos;s backend. Trying again every few seconds.</p> : <SkeletonRows rows={6} className="px-0" />}</div>;
  }

  const stats = book === "all" ? data.stats : data.by_book[book];
  const running = (open?.positions ?? []).reduce((s, p) => s + (p.unrealized ?? 0), 0);
  const today = (data.execution?.realised_today ?? 0) + running;
  const strip: Stat[] = [
    ...(book === "all" ? [{ label: "Today", value: rupees(today, true), tone: today > 0 ? "gain" as const : today < 0 ? "loss" as const : undefined, note: running ? `${rupees(running, true)} still open` : "all closed" }] : []),
    { label: "Since the start", value: rupees(stats.net_pnl, true), tone: stats.net_pnl > 0 ? "gain" : stats.net_pnl < 0 ? "loss" : undefined, note: `${stats.closed} trades, ${stats.days} days` },
    { label: "Trades won", value: stats.win_rate == null ? "-" : `${Math.round(stats.win_rate)}%`, note: `${stats.wins} of ${stats.closed}` },
    { label: "Won per ₹1 lost", value: stats.profit_factor == null ? "-" : `₹${stats.profit_factor.toFixed(2)}`, note: "above ₹1 makes money" },
    { label: "Worst fall", value: rupees(Math.abs(stats.max_drawdown)), note: "from a high point" },
  ];

  const setup = watched.find((w) => w.key === focus && w.strat === pick?.strat) ?? watched.find((w) => w.key === focus && w.hi != null) ?? watched.find((w) => w.key === focus);
  const position = positions.find((p) => p.instrument === focus);
  const seen = hist[focus] ?? [];
  const bar = bars?.points.at(-1);
  const day = istDay(bar?.t ?? seen.at(-1)?.t ?? data.generated * 1000);
  const session: [number, number] | null = bar ? [Date.parse(`${day}T09:15:00+05:30`), Date.parse(`${day}T15:30:00+05:30`)] : null;
  // Between the 5-minute bars, the line follows the feed's own prices.
  const points = bars && bar && session ? [...bars.points, ...seen.filter((p) => p.t > bar.t && p.t <= session[1])] : seen;
  const mine = (data.trades ?? []).filter((t) => t.instrument === focus);
  const dayTrades = mine.filter((t) => istDay(t.entry_ts) === day);
  const latest: Trade | undefined = dayTrades[0] ?? mine[0];
  const src = position ?? (dayTrades[0] ? dayTrades[0] : setup);
  const hi = setup?.hi ?? dayTrades[0]?.or_high;
  const lo = setup?.lo ?? dayTrades[0]?.or_low;
  const levels: ChartLevel[] = [
    ...(hi != null && lo != null ? [{ value: hi, label: "Range high", tone: "range" as const }, { value: lo, label: "Range low", tone: "range" as const }] : []),
    ...(src?.stop ? [{ value: src.stop, label: "Stop", tone: "stop" as const }] : []),
    ...(src?.target ? [{ value: src.target, label: "Target", tone: "target" as const }] : []),
  ];
  const marks: Mark[] = dayTrades.flatMap((t) => [
    ...(t.entry != null ? [{ t: parseUtc(t.entry_ts).getTime(), p: t.entry, kind: "entry" as const, short: isShort(t.side) }] : []),
    ...(t.exit != null && t.exit_ts ? [{ t: parseUtc(t.exit_ts).getTime(), p: t.exit, kind: "exit" as const, short: isShort(t.side), pnl: t.pnl }] : []),
  ]);
  const last = position?.mark ?? setup?.last ?? points.at(-1)?.p ?? null;
  const stock = focus.endsWith(".NSE");

  return (
    <div ref={root} className={shell}>
      {header}
      <Session data={data} />
      {error && <p className="text-sm text-loss" role="status">Lost touch with the backend. Showing the last figures from {formatIstTime(data.generated * 1000, { seconds: true })}.</p>}
      <StatStrip stats={strip} />
      <OpenTrades positions={positions} live={open?.live ?? false} onFocus={(id) => setPick({ id })} />

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] 2xl:grid-cols-[minmax(0,1fr)_26rem]">
        <Panel title={focus ? shortName(focus) : "No instrument yet"} aside={<>{setup && <span className="max-sm:hidden">{strategyName(setup.strat)}</span>}<strong className="text-xl text-foreground font-stretch-[84%]"><RollingNumber value={price(last)} /></strong></>}>
          <PanelBody>
            {points.length >= 2 ? <FocusChart key={focus} points={points} levels={levels} marks={marks} session={session} /> : (
              <div className="flex h-64 items-center justify-center rounded-md bg-muted/50 p-6 text-center text-sm text-muted-foreground lg:h-80">
                <p className="max-w-md">
                  {!focus ? "Nothing to chart until a strategy starts watching." : stock && !bars ? "Loading today's prices…" : stock ? "Yahoo has no prices for this stock today."
                    : "This chart builds up from the live feed while the page is open, because futures and options have no free price history."}
                </p>
              </div>
            )}
          </PanelBody>
          <PanelNote>
            {latest ? (
              <>
                <span className="font-semibold text-foreground">{latest === dayTrades[0] ? "Latest trade" : "Last trade here"}, {formatIstTime(latest.entry_ts)}: </span>
                {isShort(latest.side) ? "sold short" : "bought"} at {price(latest.entry)}
                {latest.status === "open" ? ", still open." : <>, closed at {price(latest.exit)} for <span className={cn("font-semibold", pnlTone(latest.pnl))}>{rupees(latest.pnl, true)}</span>.</>}
                {latest.setup && <span className="block">{latest.setup}</span>}
              </>
            ) : `No paper trades in ${focus ? shortName(focus) : "this instrument"} yet.`}
          </PanelNote>
        </Panel>
        <div className="relative min-w-0"><Watching className="lg:absolute lg:inset-0" strategies={data.node.strategies} book={book} focus={focus} running={data.node.running} onFocus={(id, strat) => setPick({ id, strat })} /></div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] 2xl:grid-cols-[minmax(0,1fr)_26rem]">
        <div className="relative min-w-0 lg:min-h-96"><Activity className="lg:absolute lg:inset-0" trades={trades} orders={data.orders} log={data.log} focus={focus} onFocus={(id) => setPick({ id })} /></div>
        <div className="space-y-4">
          <OrderBook books={data.books ?? {}} focus={focus} onFocus={(id) => setPick({ id })} />
          <Results key={book} stats={stats} mc={data.montecarlo} all={book === "all"} />
        </div>
      </div>
    </div>
  );
}
