"use client";

import { useCallback, useEffect, useState } from "react";
import { getIntradaySummary, updateIntradayRule } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { OpenPositions } from "./OpenPositions";
import { ShadowExecution } from "./ShadowExecution";
import { WatchList } from "./WatchList";
import { formatIstDateTime } from "@/lib/ist";

type Trade = {
  id: number; instrument: string; side: string; units: number; entry_price: number; exit_price: number | null; reason: string | null;
  pnl: number | null; status: string; entry_ts: string; strategy?: string | null; setup?: string | null;
};
type Book = { trades: Trade[]; closed: number; net_pnl: number; wins: number; open: number };
type EventRow = { id: number; ts: string; ticker: string; kind: string; detail: string };
type Summary = { rules: Record<string, string>; books: Record<string, Book>; events: EventRow[]; node: { log_age_seconds: number | null; note: string }; limits: string[] };

const rs = (n: number | null | undefined) => (n == null ? "-" : `${n < 0 ? "-" : n > 0 ? "+" : ""}Rs ${Math.abs(Math.round(n)).toLocaleString("en-IN")}`);

// [setting, label, exit modes it applies to]
const EXIT_RULES: [string, string, string[]][] = [
  ["exit_breakeven_r", "Stop to break-even at (R)", ["adaptive"]],
  ["exit_trail_start_r", "Start trailing at (R)", ["adaptive"]],
  ["exit_trail_r", "Trail distance (R)", ["trailing", "adaptive"]],
  ["exit_tight_trail_r", "Trail after target moves (R)", ["adaptive"]],
  ["exit_extend_by_r", "Move target by (R)", ["adaptive"]],
  ["exit_max_extensions", "Max target moves", ["adaptive"]],
  ["exit_scratch_after_r", "Scratch after a dip of (R)", ["adaptive"]],
  ["exit_time_stop_min", "Time stop for losers (min)", ["adaptive"]],
];

// The swing stock book's exits (backend/stock_exits.py): same rules, R = the stop distance, no time stop.
const STOCK_EXIT_RULES: [string, string, string[]][] = [
  ["stock_exit_breakeven_r", "Stop to break-even at (R)", ["adaptive"]],
  ["stock_exit_trail_start_r", "Start trailing at (R)", ["adaptive"]],
  ["stock_exit_trail_r", "Trail distance (R)", ["trailing", "adaptive"]],
  ["stock_exit_tight_trail_r", "Trail after target moves (R)", ["adaptive"]],
  ["stock_exit_extend_by_r", "Move target by (R)", ["adaptive"]],
  ["stock_exit_max_extensions", "Max target moves", ["adaptive"]],
  ["stock_exit_scratch_after_r", "Scratch after a dip of (R)", ["adaptive"]],
];

// Breakout filters and three more equity strategies. Switch key first; every one starts off.
const EXTRA: { title: string; about: string; switchKey: string; rules: [string, string][]; choice?: { key: string; label: string; options: string[] } }[] = [
  { title: "Breakout filters (futures and equity)", switchKey: "orb_filter_trend",
    about: "Only take an opening-range break that agrees with the daily trend (close vs its EMA). No daily history means no trade.",
    rules: [["orb_trend_days", "Trend EMA days"]] },
  { title: "Narrow-range filter (futures and equity)", switchKey: "orb_filter_narrow",
    about: "Only take the break when the 09:15-09:30 range is small against the 14-day ATR (a quiet open that may expand).",
    rules: [["orb_narrow_mult", "Max range, x ATR"]] },
  { title: "Gap strategy (equity)", switchKey: "gap_enabled",
    about: "Follow: a gap of the set size, then the opening range breaks the same way. Fade: a bigger gap loses its open, aiming at the prior close.",
    choice: { key: "gap_mode", label: "Mode", options: ["follow", "fade"] },
    rules: [["gap_min", "Follow min gap (%)"], ["gap_max", "Follow max gap (%)"], ["gap_fade_min", "Fade min gap (%)"], ["gap_rr", "Reward:risk"]] },
  { title: "Futures opening-range breakout on Nifty", switchKey: "fno_orb_nifty",
    about: "Each index can run its own strategies. This switch only affects Nifty; the master switch above still turns the whole futures book off.", rules: [] },
  { title: "Futures opening-range breakout on Bank Nifty", switchKey: "fno_orb_banknifty",
    about: "Same, for Bank Nifty.", rules: [] },
  { title: "PDH/PDL failed breakout on Nifty futures", switchKey: "pdhf_nifty",
    about: "Price closes beyond yesterday's high or low, then closes back inside within 15 minutes: trade the reversal, stop at the extreme (capped at 0.4x ATR), fixed target 2R. " +
      "A forward paper test only: the 5-year backtest was thin and lost on Nifty in 2025-26 (profit factor 0.75). Uses the futures lots and daily loss cap above.",
    rules: [] },
  { title: "PDH/PDL failed breakout on Bank Nifty futures", switchKey: "pdhf_banknifty",
    about: "Same idea with Bank Nifty's own numbers: 30 minutes to come back inside, stop capped at 0.3x ATR, fixed target 3R. Profit factor 1.40 in 2022-24 but only 1.03 in 2025-26, so a forward paper test only.", rules: [] },
  { title: "30-minute range retest on Nifty futures", switchKey: "retest_nifty",
    about: "Price closes outside the 09:15-09:45 range, comes back inside, then closes outside the same side again within 60 minutes. Skips ranges wider than 0.5%. " +
      "Stop at the other side, fixed target 1.5R. A forward paper test only: profit factor 1.07 over 5 years, negative in 2025-26.",
    rules: [] },
  { title: "30-minute range retest on Bank Nifty futures", switchKey: "retest_banknifty",
    about: "Same rule on Bank Nifty, where it lost clearly in the backtest (profit factor 0.80). Leave off unless you want to test it.", rules: [] },
  { title: "EMA trend (equity)", switchKey: "trend_enabled",
    about: "5-minute fast/slow EMA cross after at least the slow EMA's bars; stop at a multiple of the 5-minute ATR.",
    rules: [["trend_fast", "Fast EMA"], ["trend_slow", "Slow EMA"], ["trend_atr_mult", "Stop, x ATR"], ["trend_rr", "Reward:risk"]] },
  { title: "VWAP pullback (equity, Upstox feed only)", switchKey: "vwap_enabled",
    about: "On a day that has stayed on one side of a sloping VWAP, enter on a touch of VWAP. Needs traded volume, which only the Upstox feed carries.",
    rules: [["vwap_touch_pct", "Touch band (%)"], ["vwap_min_above", "Share of bars on the side"], ["vwap_atr_mult", "Stop, x ATR"], ["vwap_rr", "Reward:risk"]] },
  { title: "Stocks in Play volume breakout (equity, Upstox feed only)", switchKey: "sip_enabled",
    about: "Picks up to three stocks with at least 3x their usual opening volume, enters the first 5-minute candle break, and uses a half-ATR stop.",
    rules: [["sip_risk_rupees", "Risk per trade (Rs)"], ["sip_max_notional", "Max per position (Rs)"]] },
];

// Hedges (nautilus/india_nt/hedge.py): both off until switched on, paper only, never sent to a broker.
const HEDGES: { title: string; about: string; switchKey: string; rules: [string, string][] }[] = [
  { title: "Market hedge (Nifty futures against the equity book)", switchKey: "hedge_mkt_enabled",
    about: "When open stock trades lean long or short by at least the set amount, holds Nifty futures the other way, in whole lots. " +
      "One Nifty lot is worth about Rs 17 lakh, so a lean smaller than half a lot is not hedged. Checked once a minute, closed at 15:15.",
    rules: [["hedge_mkt_min_exposure", "Hedge from a lean of (Rs)"], ["hedge_mkt_ratio", "Share of lean to offset"], ["hedge_mkt_max_lots", "Max lots"]] },
  { title: "Options protection (index futures book)", switchKey: "hedge_opt_enabled",
    about: "When a futures trade opens, buys the nearest-expiry put (for a long) or call (for a short) just beyond its stop, so a jump " +
      "through the stop is capped. Skipped if the premium costs more than the set amount. Sold when the futures trade closes.",
    rules: [["hedge_opt_max_cost", "Max premium per trade (Rs)"]] },
];

const GROUPS: { key: "futures" | "equity" | "options"; title: string; about: string; switchKey: string; rules: [string, string][] }[] = [
  { key: "futures", title: "Index futures (Nifty, Bank Nifty)", about: "Opening-range breakout, 1 lot, square-off 15:15 IST.", switchKey: "fno_enabled",
    rules: [["fno_lots", "Lots"], ["fno_rr", "Reward:risk"], ["fno_daily_loss_cap", "Daily loss cap (Rs)"]] },
  { key: "equity", title: "Equity intraday (10 stocks, long and short)", about: "Opening-range breakout sized by risk per trade, square-off 15:15 IST.", switchKey: "eq_enabled",
    rules: [["eq_risk_rupees", "Risk per trade (Rs)"], ["eq_max_notional", "Max per position (Rs)"], ["eq_max_positions", "Max open"], ["eq_rr", "Reward:risk"], ["eq_daily_loss_cap", "Daily loss cap (Rs)"]] },
  { key: "options", title: "Nifty options (long calls and puts only)", about: "Buys at-the-money on a breakout. You can lose at most the premium.", switchKey: "opt_enabled",
    rules: [["opt_lots", "Lots"], ["opt_stop_pct", "Stop on premium (%)"], ["opt_target_pct", "Target on premium (%)"], ["opt_max_premium", "Max premium (Rs)"], ["opt_daily_loss_cap", "Daily loss cap (Rs)"]] },
];

export function IntradayPanel() {
  const [data, setData] = useState<Summary | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const load = useCallback(() => { getIntradaySummary().then((d) => setData(d as Summary)).catch(() => toast.error("Could not load intraday summary")); }, []);
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);

  const save = async (key: string, value: string) => {
    try {
      const r = (await updateIntradayRule(key, value)) as { rules: Record<string, string> };
      setData((d) => (d ? { ...d, rules: r.rules } : d));
      setDraft((x) => { const n = { ...x }; delete n[key]; return n; });
      toast.success("Saved");
    } catch (e) { toast.error(e instanceof Error ? e.message : "Not saved"); }
  };

  if (!data) return <p className="p-6 text-muted-foreground">Loading...</p>;
  const mode = data.rules.reactor_mode;
  return (
    <div className="p-6 space-y-6">
      <OpenPositions />
      <ShadowExecution />
      <WatchList />
      <div className="rounded-md border border-border p-3 text-sm space-y-1">
        {data.limits.map((l) => <p key={l} className="text-muted-foreground">{l}</p>)}
        <p className="text-muted-foreground">{data.node.note}</p>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Stock stop and target alerts</CardTitle>
          <CardDescription>
            Watches your open stock paper trades on live prices. Alert mode only messages you. Auto mode also closes the paper trade. Exits:
            Fixed closes only at the stop and target. Trailing and Adaptive move the stop up behind a winner (1R = the stop distance, 5% by
            default), and Adaptive also moves the target out on a strong push and closes a loser that recovers after a deep dip.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <Badge variant={mode === "auto" ? "destructive" : "default"}>{mode === "auto" ? "Auto: closes paper trades" : "Alert only"}</Badge>
          <Button size="sm" variant="outline" onClick={() => save("reactor_mode", mode === "auto" ? "alert" : "auto")}>
            Switch to {mode === "auto" ? "alert only" : "auto"}
          </Button>
          {[["reactor_stop_pct", "Stop (%)"], ["reactor_target_pct", "Target (%)"]].map(([k, label]) => (
            <label key={k} className="flex items-center gap-1">
              {label}
              <Input className="w-20 h-8" value={draft[k] ?? data.rules[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
              {draft[k] != null && <Button size="sm" onClick={() => save(k, draft[k])}>Save</Button>}
            </label>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-muted-foreground">Exits</span>
          {(["fixed", "trailing", "adaptive"] as const).map((m) => (
            <Button key={m} size="sm" variant={data.rules.stock_exit_mode === m ? "default" : "outline"} onClick={() => save("stock_exit_mode", m)}>
              {m === "fixed" ? "Fixed" : m === "trailing" ? "Trailing stop" : "Adaptive"}
            </Button>
          ))}
        </div>
        <div className="flex flex-wrap gap-3">
          {STOCK_EXIT_RULES.filter(([, , modes]) => modes.includes(data.rules.stock_exit_mode)).map(([k, label]) => (
            <label key={k} className="flex items-center gap-1">
              {label}
              <Input className="w-20 h-8" value={draft[k] ?? data.rules[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
              {draft[k] != null && <Button size="sm" onClick={() => save(k, draft[k])}>Save</Button>}
            </label>
          ))}
        </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Exits (all intraday books)</CardTitle>
          <CardDescription>
            Distances are in R, the trade&apos;s first risk (entry to first stop). Adaptive: winners move the stop to break-even, then trail, and
            the target moves out on a strong push. Losers are closed early if they recover after a deep dip (scratch) or stay under water too long
            (time stop). Set a number to 0 to turn that rule off.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            {(["fixed", "trailing", "adaptive"] as const).map((m) => (
              <Button key={m} size="sm" variant={data.rules.exit_mode === m ? "default" : "outline"} onClick={() => save("exit_mode", m)}>
                {m === "fixed" ? "Fixed" : m === "trailing" ? "Trailing stop" : "Adaptive"}
              </Button>
            ))}
          </div>
          <div className="flex flex-wrap gap-3">
            {EXIT_RULES.filter(([, , modes]) => modes.includes(data.rules.exit_mode)).map(([k, label]) => (
              <label key={k} className="flex items-center gap-1">
                {label}
                <Input className="w-20 h-8" value={draft[k] ?? data.rules[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
                {draft[k] != null && <Button size="sm" onClick={() => save(k, draft[k])}>Save</Button>}
              </label>
            ))}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Daily verdict</CardTitle>
          <CardDescription>
            When this is on, a HIGH RISK (red) verdict on Today stops the intraday books opening new trades that day. Red means big swings are likely, not that prices will fall. Open trades are still managed.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3 text-sm">
          <Badge variant={data.rules.intraday_follow_verdict === "1" ? "default" : "secondary"}>
            {data.rules.intraday_follow_verdict === "1" ? "Following the verdict" : "Ignoring the verdict"}
          </Badge>
          <Button size="sm" variant="outline" onClick={() => save("intraday_follow_verdict", data.rules.intraday_follow_verdict === "1" ? "0" : "1")}>
            {data.rules.intraday_follow_verdict === "1" ? "Stop following" : "Follow the verdict"}
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">More strategies and breakout filters</CardTitle>
          <CardDescription>
            Off until you turn them on. The equity extras share the equity book below with the main ORB, so only one strategy can hold a stock at
            a time. Rules were fixed before any backtest; judge each on net P&amp;L after costs over many trades, not a few.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {EXTRA.map((g) => {
            const on = data.rules[g.switchKey] === "1";
            return (
              <div key={g.switchKey} className="space-y-2 border-t border-border pt-3 first:border-t-0 first:pt-0">
                <div className="flex items-center justify-between gap-3">
                  <p className="font-medium">{g.title}</p>
                  <div className="flex items-center gap-2">
                    <Badge variant={on ? "default" : "secondary"}>{on ? "On" : "Off"}</Badge>
                    <Button size="sm" variant="outline" onClick={() => save(g.switchKey, on ? "0" : "1")}>{on ? "Turn off" : "Turn on"}</Button>
                  </div>
                </div>
                <p className="text-sm text-muted-foreground">{g.about}</p>
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  {g.choice && (
                    <span className="flex items-center gap-1">
                      {g.choice.label}
                      {g.choice.options.map((o) => (
                        <Button key={o} size="sm" variant={data.rules[g.choice!.key] === o ? "default" : "outline"} onClick={() => save(g.choice!.key, o)}>{o}</Button>
                      ))}
                    </span>
                  )}
                  {g.rules.map(([k, label]) => (
                    <label key={k} className="flex items-center gap-1">
                      {label}
                      <Input className="w-20 h-8" value={draft[k] ?? data.rules[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
                      {draft[k] != null && <Button size="sm" onClick={() => save(k, draft[k])}>Save</Button>}
                    </label>
                  ))}
                </div>
              </div>
            );
          })}
        </CardContent>
      </Card>

      {GROUPS.map((g) => {
        const b = data.books[g.key];
        const on = data.rules[g.switchKey] === "1";
        return (
          <Card key={g.key}>
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-3">
                <CardTitle className="text-lg">{g.title}</CardTitle>
                <div className="flex items-center gap-2">
                  <Badge variant={on ? "default" : "secondary"}>{on ? "On" : "Off"}</Badge>
                  <Button size="sm" variant="outline" onClick={() => save(g.switchKey, on ? "0" : "1")}>{on ? "Turn off" : "Turn on"}</Button>
                </div>
              </div>
              <CardDescription>{g.about}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm">
                {b.closed} closed, {b.open} open, win rate {b.closed ? Math.round((100 * b.wins) / b.closed) : 0}%,
                net <span className={b.net_pnl < 0 ? "text-red-500" : "text-green-500"}>{rs(b.net_pnl)}</span> after approximate fees
              </p>
              <div className="flex flex-wrap gap-3 text-sm">
                {g.rules.map(([k, label]) => (
                  <label key={k} className="flex items-center gap-1">
                    {label}
                    <Input className="w-24 h-8" value={draft[k] ?? data.rules[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
                    {draft[k] != null && <Button size="sm" onClick={() => save(k, draft[k])}>Save</Button>}
                  </label>
                ))}
              </div>
              <TradeTable trades={b.trades} />
            </CardContent>
          </Card>
        );
      })}


      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Hedges</CardTitle>
          <CardDescription>
            Paper only and off until you turn them on. A hedge never reaches Kite or Upstox, even when a book is in shadow or live mode. It costs
            fees and premium and trims winners as well as losers, so judge it by whether it cuts the worst days, not by its own P&amp;L.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {HEDGES.map((g) => {
            const on = data.rules[g.switchKey] === "1";
            return (
              <div key={g.switchKey} className="space-y-2 border-t border-border pt-3 first:border-t-0 first:pt-0">
                <div className="flex items-center justify-between gap-3">
                  <p className="font-medium">{g.title}</p>
                  <div className="flex items-center gap-2">
                    <Badge variant={on ? "default" : "secondary"}>{on ? "On" : "Off"}</Badge>
                    <Button size="sm" variant="outline" onClick={() => save(g.switchKey, on ? "0" : "1")}>{on ? "Turn off" : "Turn on"}</Button>
                  </div>
                </div>
                <p className="text-sm text-muted-foreground">{g.about}</p>
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  {g.rules.map(([k, label]) => (
                    <label key={k} className="flex items-center gap-1">
                      {label}
                      <Input className="w-24 h-8" value={draft[k] ?? data.rules[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
                      {draft[k] != null && <Button size="sm" onClick={() => save(k, draft[k])}>Save</Button>}
                    </label>
                  ))}
                </div>
              </div>
            );
          })}
          {data.books.hedges && (
            <div className="space-y-2 border-t border-border pt-3">
              <p className="text-sm">
                {data.books.hedges.closed} closed, {data.books.hedges.open} open, net{" "}
                <span className={data.books.hedges.net_pnl < 0 ? "text-red-500" : "text-green-500"}>{rs(data.books.hedges.net_pnl)}</span> after approximate fees
              </p>
              <TradeTable trades={data.books.hedges.trades} />
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3"><CardTitle className="text-lg">Recent alerts</CardTitle></CardHeader>
        <CardContent className="space-y-1 text-sm">
          {data.events.length === 0 && <p className="text-muted-foreground">Nothing yet.</p>}
          {data.events.map((e) => <p key={e.id}><span className="text-muted-foreground">{formatIstDateTime(e.ts)} IST</span> {e.kind.toUpperCase()} {e.ticker} {e.detail}</p>)}
        </CardContent>
      </Card>
    </div>
  );
}

function TradeTable({ trades }: { trades: Trade[] }) {
  return trades.length === 0 ? (
    <p className="text-sm text-muted-foreground">No trades yet. The first chance is the next market session (09:15 IST).</p>
  ) : (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead><tr className="text-left text-muted-foreground"><th className="pr-3">Opened (IST)</th><th className="pr-3">Instrument</th><th className="pr-3">Side</th><th className="pr-3">Units</th><th className="pr-3">In</th><th className="pr-3">Out</th><th className="pr-3">Strategy</th><th className="pr-3">Why</th><th>P&L</th></tr></thead>
        <tbody>
          {trades.slice(0, 15).map((t) => (
            <tr key={t.id} className="border-t border-border">
              <td className="pr-3">{t.entry_ts ? formatIstDateTime(t.entry_ts) : "-"}</td><td className="pr-3">{t.instrument}</td><td className="pr-3">{t.side}</td>
              <td className="pr-3">{t.units}</td><td className="pr-3">{t.entry_price?.toFixed(2)}</td><td className="pr-3">{t.exit_price?.toFixed(2) ?? "-"}</td>
              <td className="pr-3" title={t.setup ?? undefined}>{(t.strategy ?? "").replace(/ \(.*\)$/, "") || "-"}</td>
              <td className="pr-3">{t.reason ?? t.status}</td><td className={(t.pnl ?? 0) < 0 ? "text-red-500" : "text-green-500"}>{rs(t.pnl)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
