"use client";

import { useCallback, useEffect, useState } from "react";
import { getSwingPaperSummary, setSwingPaperEnabled } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";

type Row = {
  id: number; rule: string; symbol: string; status: string; entry_date: string | null; entry: number | null; qty: number | null;
  stop: number | null; exit_date: string | null; exit: number | null; reason: string | null; net: number | null; held: number;
};
type Book = { open: number; closed: number; net: number; wins: number; win_rate: number | null };
type Summary = {
  started: string | null; days_in: number | null; test_days: number; last_bar: string | null; enabled: boolean;
  books: Record<string, Book>; trades: Row[]; backtest: Record<string, string>;
};

const rs = (n: number | null | undefined) => (n == null ? "-" : `${n < 0 ? "-" : n > 0 ? "+" : ""}Rs ${Math.abs(Math.round(n)).toLocaleString("en-IN")}`);
const TITLE: Record<string, string> = {
  pullback: "Pullback in an uptrend (2-day RSI under 10), sold on a close above the 5-day average",
  breakout: "20-day breakout on 1.5x volume, held until a close below the 10-day low",
};

export function SwingPaperBook() {
  const [d, setD] = useState<Summary | null>(null);
  const load = useCallback(() => { getSwingPaperSummary().then((x) => setD(x as Summary)).catch(() => toast.error("Could not load the swing paper book")); }, []);
  useEffect(() => { load(); }, [load]);
  if (!d) return <p className="p-6 text-muted-foreground">Loading...</p>;

  const toggle = async () => {
    try { setD((await setSwingPaperEnabled(!d.enabled)) as Summary); toast.success("Saved"); }
    catch (e) { toast.error(e instanceof Error ? e.message : "Not saved"); }
  };

  return (
    <div className="p-6 space-y-6">
      <Card>
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between gap-3">
            <CardTitle className="text-lg">Swing paper test (3 months)</CardTitle>
            <div className="flex items-center gap-2">
              <Badge variant={d.enabled ? "default" : "secondary"}>{d.enabled ? "On" : "Off"}</Badge>
              <Button size="sm" variant="outline" onClick={toggle}>{d.enabled ? "Turn off" : "Turn on"}</Button>
            </div>
          </div>
          <CardDescription>
            The two rules that made money in both halves of the 10-year backtest, with the 200-day filter (stock above its 200-day
            average, 50-day above the 200-day). Updated once a day after the close from Yahoo daily bars: entries at the next open,
            exits as in the backtest. Paper only, nothing reaches a broker. The edge in the backtest was thin, so judge this on many
            trades after costs, not a few.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p>
            {d.started ? <>Started on {d.started}, day {d.days_in} of about {d.test_days}. Last day processed: {d.last_bar ?? "-"}.</>
              : <>Starts after the next market close, when the daily job first runs.</>}
          </p>
          {Object.entries(d.books).map(([rule, b]) => (
            <div key={rule} className="border-t border-border pt-2">
              <p className="font-medium">{TITLE[rule] ?? rule}</p>
              <p>
                {b.closed} closed, {b.open} open{b.win_rate != null && <>, win rate {b.win_rate}%</>}, net{" "}
                <span className={b.net < 0 ? "text-red-500" : "text-green-500"}>{rs(b.net)}</span> after costs
              </p>
              <p className="text-muted-foreground">Backtest: {d.backtest[rule]}</p>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3"><CardTitle className="text-lg">Trades</CardTitle></CardHeader>
        <CardContent>
          {d.trades.length === 0 ? (
            <p className="text-sm text-muted-foreground">No trades yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="pr-3">Rule</th><th className="pr-3">Stock</th><th className="pr-3">Bought</th><th className="pr-3 text-right">Qty</th>
                    <th className="pr-3 text-right">In</th><th className="pr-3 text-right">Stop</th><th className="pr-3">Sold</th>
                    <th className="pr-3 text-right">Out</th><th className="pr-3">Why</th><th className="text-right">Net</th>
                  </tr>
                </thead>
                <tbody>
                  {d.trades.map((t) => (
                    <tr key={t.id} className="border-t border-border">
                      <td className="pr-3">{t.rule}</td><td className="pr-3 font-medium">{t.symbol}</td><td className="pr-3">{t.entry_date}</td>
                      <td className="pr-3 text-right">{t.qty}</td><td className="pr-3 text-right">{t.entry?.toFixed(2)}</td>
                      <td className="pr-3 text-right">{t.stop?.toFixed(2)}</td><td className="pr-3">{t.exit_date ?? "open"}</td>
                      <td className="pr-3 text-right">{t.exit?.toFixed(2) ?? "-"}</td><td className="pr-3">{t.reason ?? `held ${t.held}d`}</td>
                      <td className={`text-right ${(t.net ?? 0) < 0 ? "text-red-500" : "text-green-500"}`}>{rs(t.net)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
