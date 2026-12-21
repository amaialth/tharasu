"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Bell, Check, ChevronDown, ChevronsUpDown, ArrowDown, ArrowUp, Loader2, RefreshCw, Star } from "lucide-react";
import { toast } from "sonner";
import { getChartData, getRecommendations, getWatchlist, openPaperTrade } from "@/lib/api";
import type { WatchlistItem } from "@/lib/types";
import { formatIstTime } from "@/lib/ist";
import { cn, errorMessage } from "@/lib/utils";
import { Button, buttonVariants } from "@/components/ui/button";
import { Change } from "@/components/kit/Change";
import { Panel, PanelNote, SkeletonRows } from "@/components/kit/Panel";
import { PriceLine, type PricePoint } from "@/components/kit/PriceLine";
import { RangeBar } from "@/components/kit/RangeBar";
import { Segmented } from "@/components/kit/Segmented";

// One signal behind a pick (backend/recommender.py _analyze_stock, plus the
// FII/DII, event and sector-concentration signals the _apply_* filters add).
type RecommendationSignal = {
  type: string;
  direction: "BULLISH" | "BEARISH" | "FADE" | "NEUTRAL";
  value: string;
  weight: number;
};

// One ranked stock (backend/recommender.py _analyze_stock + _apply_* filters).
type Recommendation = {
  ticker: string;
  symbol: string;
  price: number;
  change_pct: number;
  rsi: number | null;
  score: number;
  direction: "STRONG BUY" | "BUY" | "NEUTRAL" | "SELL" | "STRONG SELL";
  confidence: "HIGH" | "MEDIUM" | "LOW";
  success_probability: number;
  calibrated_probability?: number | null;
  calibration_trades?: number;
  signals: RecommendationSignal[];
  bullish_signal_count: number;
  bearish_signal_count: number;
  near_support: number;
  near_resistance: number;
  market_bias_applied?: string;
  sector?: string;
  concentration_warning?: string | null;
  concentration_breach?: boolean;
  event_warning?: string;
  upcoming_events?: unknown[];
};

// GET /api/recommend/ (backend/recommender.py recommend).
type RecommendationsResponse = {
  universe: string;
  total_analyzed: number;
  total_with_signals: number;
  market_bias: unknown;
  today_market_events: unknown[];
  concentration_summary: unknown;
  active_regime: string | null;
  regime_weight_overrides_active: number;
  strong_buys: Recommendation[];
  buys: Recommendation[];
  sells: Recommendation[];
  strong_sells: Recommendation[];
};

type Side = "buy" | "sell";
type SortKey = "score" | "ticker" | "change_pct" | "odds";

const odds = (p: Recommendation) => p.calibrated_probability ?? p.success_probability;
const price = (v: number) => v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const sentence = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();

/** The two heaviest signals that point the same way as the pick. */
function why(p: Recommendation) {
  const sign = Math.sign(p.score);
  return p.signals
    .filter((s) => Math.sign(s.weight) === sign)
    .sort((a, b) => Math.abs(b.weight) - Math.abs(a.weight))
    .slice(0, 2)
    .map((s) => s.type)
    .join(", ");
}

/** What pushed the score up or down, and the price between its levels. */
function PickDetail({ pick }: { pick: Recommendation }) {
  const [points, setPoints] = useState<PricePoint[] | null>(null);
  const [tracking, setTracking] = useState<"idle" | "busy" | "done">("idle");

  useEffect(() => {
    let live = true;
    getChartData(pick.ticker)
      .then((d) => { if (live) setPoints((d as { data?: PricePoint[] }).data ?? []); })
      .catch(() => { if (live) setPoints([]); });
    return () => { live = false; };
  }, [pick.ticker]);

  const levels = useMemo(
    () => [{ value: pick.near_support, label: "Support" }, { value: pick.near_resistance, label: "Resistance" }],
    [pick.near_support, pick.near_resistance],
  );
  const signals = [...pick.signals].sort((a, b) => Math.abs(b.weight) - Math.abs(a.weight));
  const heaviest = Math.max(...signals.map((s) => Math.abs(s.weight)), 1);

  const track = async () => {
    setTracking("busy");
    try {
      await openPaperTrade({
        ticker: pick.ticker,
        source: "recommendation",
        strategy: "Recommendation Engine (combined signals)",
        signal: pick.direction,
        score: pick.score,
        confidence: pick.confidence,
        success_probability: pick.success_probability,
        triggered_signals: pick.signals,
      });
      setTracking("done");
      toast.success(`${pick.ticker} tracked at \u20B9${price(pick.price)}`, {
        description: "Paper trade opened. Its result shows after 1, 3, 5 and 10 days.",
        duration: 6000,
        action: { label: "View paper trades", onClick: () => { window.location.href = "/paper"; } },
      });
    } catch (e) {
      setTracking("idle");
      toast.error(errorMessage(e, "Failed to track"));
    }
  };

  return (
    <div className="unfold grid gap-x-8 gap-y-5 bg-muted/60 px-4 py-4 whitespace-normal lg:grid-cols-2">
      <div className="min-w-0">
        <p className="mb-2 text-sm text-muted-foreground">
          Score <strong className="text-foreground">{pick.score.toFixed(2)}</strong>, {pick.confidence.toLowerCase()} confidence{pick.rsi != null && <>, RSI {pick.rsi}</>}. {pick.calibrated_probability != null ? `Past picks like this won ${pick.calibrated_probability}% of the time.` : `Estimated chance ${pick.success_probability}%, not yet checked against results.`}
        </p>
        <ul className="space-y-1.5">
          {signals.map((s, i) => (
            <li key={`${s.type}-${i}`} className="grid grid-cols-[minmax(0,1fr)_7rem_3rem] items-center gap-2 text-sm" title={s.value}>
              <span className="truncate">{s.type}</span>
              <span className="relative h-2.5 border-l border-foreground/30" style={{ marginLeft: "50%" }}>
                <span
                  className={cn("grow-x absolute inset-y-0", s.weight >= 0 ? "left-0 origin-left rounded-r-sm bg-gain" : "right-full origin-right rounded-l-sm bg-loss")}
                  style={{ width: `${(Math.abs(s.weight) / heaviest) * 100}%`, "--i": i } as React.CSSProperties}
                />
              </span>
              <span className="text-right"><Change value={s.weight} suffix="" /></span>
            </li>
          ))}
        </ul>
        {(pick.event_warning || pick.concentration_warning) && (
          <p className="mt-3 text-sm text-caution">{[pick.event_warning, pick.concentration_warning].filter(Boolean).join(" ")}</p>
        )}
      </div>
      <div className="flex min-w-0 flex-col justify-between gap-4">
        {points === null ? <div className="h-36 animate-pulse rounded bg-muted" /> : points.length > 1 ? (
          <PriceLine className="text-primary" points={points} levels={levels} label={pick.ticker} height={120} />
        ) : <p className="text-sm text-muted-foreground">No price history for {pick.ticker}.</p>}
        <div className="flex flex-wrap gap-2">
          <Link href={`/analysis?ticker=${encodeURIComponent(pick.ticker)}`} className={buttonVariants()}>Analyze {pick.ticker}</Link>
          <Button variant="outline" onClick={track} disabled={tracking !== "idle"} className={cn(tracking === "done" && "border-gain text-gain disabled:opacity-100")}>
            {tracking === "busy" && <Loader2 className="animate-spin" />}
            {tracking === "done" && <Check className="animate-in zoom-in-50 duration-300" />}
            {tracking === "done" ? "Tracked" : "Track as paper trade"}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function TodayPicks({ universe = "nifty100" }: { universe?: string }) {
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [data, setData] = useState<RecommendationsResponse | null>(null);
  const [lastRun, setLastRun] = useState<Date | null>(null);
  const [watched, setWatched] = useState<string[]>([]);
  const [chosenSide, setSide] = useState<Side | null>(null);
  const [openTicker, setOpenTicker] = useState<string | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; down: boolean }>({ key: "score", down: true });

  // Fetches picks; callers that need the spinner set `loading` first.
  const fetchData = useCallback(
    (fresh = false) =>
      Promise.all([
        getRecommendations(universe, 2, fresh) as Promise<RecommendationsResponse>,
        getWatchlist().catch(() => []) as Promise<WatchlistItem[]>,
      ])
        .then(([result, watchlist]) => {
          setData(result);
          setFailed(false);
          setLastRun(new Date());
          const tickers = (watchlist || []).map((w) => w.ticker);
          setWatched(tickers);
          const matches = [...(result.strong_buys || []), ...(result.buys || [])].filter((p) => tickers.includes(p.ticker));
          if (matches.length > 0) {
            toast.success(`${matches.length} watchlist stock${matches.length > 1 ? "s" : ""} in today's picks: ${matches.map((m) => m.ticker).join(", ")}`, {
              duration: 6000,
              icon: <Bell className="h-4 w-4" />,
            });
          }
        })
        .catch(() => setFailed(true))
        .finally(() => setLoading(false)),
    [universe],
  );

  const load = () => {
    setLoading(true);
    return fetchData(true);
  };

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const buys = useMemo(() => [...(data?.strong_buys ?? []), ...(data?.buys ?? [])], [data]);
  const sells = useMemo(() => [...(data?.strong_sells ?? []), ...(data?.sells ?? [])], [data]);
  const side: Side = chosenSide ?? (buys.length === 0 && sells.length > 0 ? "sell" : "buy");

  const rows = useMemo(() => {
    const value = (p: Recommendation) => (sort.key === "score" ? Math.abs(p.score) : sort.key === "odds" ? odds(p) : p[sort.key]);
    return [...(side === "buy" ? buys : sells)].sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      const order = typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y);
      return sort.down ? -order : order;
    });
  }, [buys, sells, side, sort]);

  const heading = (key: SortKey, label: string, className?: string, title?: string) => {
    const active = sort.key === key;
    const Icon = !active ? ChevronsUpDown : sort.down ? ArrowDown : ArrowUp;
    return (
      <th className={cn("h-9 px-2 font-medium", className)} aria-sort={active ? (sort.down ? "descending" : "ascending") : undefined} title={title}>
        <button type="button" onClick={() => setSort({ key, down: active ? !sort.down : key !== "ticker" })} className={cn("inline-flex items-center gap-1 hover:text-foreground", active && "text-foreground")}>
          {label}<Icon className={cn("size-3.5", !active && "opacity-50")} aria-hidden />
        </button>
      </th>
    );
  };

  return (
    <Panel
      title="Picks"
      aside={
        <>
          <span className="hidden sm:inline">
            {universe.toUpperCase().replace("NIFTY", "Nifty ")}{lastRun && `, updated ${formatIstTime(lastRun)} IST`}
            {data && data.regime_weight_overrides_active > 0 && `, ${data.regime_weight_overrides_active} weights set for this trend`}
          </span>
          <Button variant="ghost" size="sm" onClick={load} disabled={loading}>
            <RefreshCw className={cn(loading && "animate-spin")} /> Refresh
          </Button>
          <Link href="/discover" className={buttonVariants({ variant: "ghost", size: "sm" })}>All picks</Link>
        </>
      }
    >
      <div className="px-4 pb-3">
        <Segmented<Side>
          label="Which picks"
          value={side}
          onChange={(s) => { setSide(s); setOpenTicker(null); }}
          options={[{ value: "buy", label: `Buy ${buys.length}` }, { value: "sell", label: `Avoid or exit ${sells.length}` }]}
        />
      </div>

      {loading && !data ? <SkeletonRows rows={6} /> : failed && !data ? (
        <PanelNote>Picks could not be loaded. Check that the backend is running, then press Refresh.</PanelNote>
      ) : rows.length === 0 ? (
        <PanelNote className="py-8 text-center">
          {side === "buy" ? "No buy setups right now. Nothing to buy is not the same as a risky market." : "Nothing to avoid or exit right now."}
        </PanelNote>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-t text-left text-muted-foreground">
              <tr>
                {heading("ticker", "Stock", "pl-4")}
                {heading("score", "Signal", undefined, "Sorted by the strength of the score")}
                <th className="px-2 text-right font-medium">Price</th>
                {heading("change_pct", "Day", "text-right")}
                <th className="hidden px-2 font-medium md:table-cell">Support to resistance</th>
                <th className="hidden px-2 font-medium 2xl:table-cell">Why</th>
                {heading("odds", "Won before", "hidden text-right sm:table-cell", "How often past picks like this won, from closed paper trades")}
                <th className="w-10 pr-4"><span className="sr-only">Details</span></th>
              </tr>
            </thead>
            <tbody key={side}>
              {rows.map((p, i) => {
                const open = openTicker === p.ticker;
                const toggle = () => setOpenTicker(open ? null : p.ticker);
                return (
                  <Fragment key={p.ticker}>
                    <tr onClick={toggle} style={{ "--i": i } as React.CSSProperties} className={cn("row-in cursor-pointer border-t transition-colors hover:bg-muted/60", open && "bg-muted/60")}>
                      <td className="py-2 pr-2 pl-4 whitespace-nowrap">
                        <span className="font-semibold">{p.ticker}</span>
                        {watched.includes(p.ticker) && <Star className="ml-1.5 inline size-3.5 fill-caution text-caution" aria-label="On your watchlist" />}
                      </td>
                      <td className={cn("px-2 font-semibold whitespace-nowrap", side === "buy" ? "text-gain" : "text-loss")}>{sentence(p.direction)}</td>
                      <td className="px-2 text-right">{price(p.price)}</td>
                      <td className="px-2 text-right"><Change value={p.change_pct} /></td>
                      <td className="hidden px-2 md:table-cell"><RangeBar low={p.near_support} value={p.price} high={p.near_resistance} lowLabel="Support" highLabel="resistance" /></td>
                      <td className="hidden max-w-60 px-2 leading-tight font-stretch-[88%] text-muted-foreground 2xl:table-cell">{why(p)}</td>
                      <td
                        className="hidden px-2 text-right sm:table-cell"
                        title={p.calibrated_probability != null
                          ? `The engine's formula says ${p.success_probability}%. Past picks like this won ${p.calibrated_probability}% of the time (${p.calibration_trades ?? 0} closed paper trades).`
                          : "Not yet checked against results: fewer than 20 closed paper trades."}
                      >
                        {odds(p)}%{p.calibrated_probability == null && <span className="text-muted-foreground"> unchecked</span>}
                      </td>
                      <td className="pr-4 text-right">
                        <button type="button" aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} details for ${p.ticker}`} onClick={(e) => { e.stopPropagation(); toggle(); }} className="inline-flex size-8 items-center justify-center rounded-md hover:bg-muted">
                          <ChevronDown className={cn("size-4 transition-transform duration-300 ease-out-expo", open && "rotate-180")} aria-hidden />
                        </button>
                      </td>
                    </tr>
                    {open && <tr><td colSpan={8} className="p-0"><PickDetail pick={p} /></td></tr>}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
