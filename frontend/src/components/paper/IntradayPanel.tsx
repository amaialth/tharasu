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
import { formatIstDateTime } from "@/lib/ist";

type Trade = {
  id: number; instrument: string; side: string; units: number; entry_price: number; exit_price: number | null; reason: string | null;
  pnl: number | null; status: string; entry_ts: string;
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
      <div className="rounded-md border border-border p-3 text-sm space-y-1">
        {data.limits.map((l) => <p key={l} className="text-muted-foreground">{l}</p>)}
        <p className="text-muted-foreground">{data.node.note}</p>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Stock stop and target alerts</CardTitle>
          <CardDescription>Watches your open stock paper trades on live prices. Alert mode only messages you. Auto mode also closes the paper trade.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3 text-sm">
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
            When this is on, a STAND DOWN verdict on Today stops the intraday books opening new trades that day. Open trades are still managed.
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
              {b.trades.length === 0 ? (
                <p className="text-sm text-muted-foreground">No trades yet. The first chance is the next market session (09:15 IST).</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead><tr className="text-left text-muted-foreground"><th className="pr-3">Opened (IST)</th><th className="pr-3">Instrument</th><th className="pr-3">Side</th><th className="pr-3">Units</th><th className="pr-3">In</th><th className="pr-3">Out</th><th className="pr-3">Why</th><th>P&L</th></tr></thead>
                    <tbody>
                      {b.trades.slice(0, 15).map((t) => (
                        <tr key={t.id} className="border-t border-border">
                          <td className="pr-3">{t.entry_ts ? formatIstDateTime(t.entry_ts) : "-"}</td><td className="pr-3">{t.instrument}</td><td className="pr-3">{t.side}</td>
                          <td className="pr-3">{t.units}</td><td className="pr-3">{t.entry_price?.toFixed(2)}</td><td className="pr-3">{t.exit_price?.toFixed(2) ?? "-"}</td>
                          <td className="pr-3">{t.reason ?? t.status}</td><td className={(t.pnl ?? 0) < 0 ? "text-red-500" : "text-green-500"}>{rs(t.pnl)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        );
      })}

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
