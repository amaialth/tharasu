"use client";

import { formatIstDateTime } from "@/lib/ist";
import { useEffect, useState } from "react";
import { getIntradayBacktests } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

type Result = {
  trades: number; win_rate?: number; net?: number; avg_win?: number; avg_loss?: number; profit_factor?: number | null;
  max_drawdown?: number; days?: number; reasons?: Record<string, number>; long_short?: Record<string, number>; months?: Record<string, number>;
};
type Backtest = { name: string; title: string; start: string; end: string; generated: string; limits: string[]; results: Record<string, Result> };

// A drawdown is a fall, so it reads as a loss whatever sign the backtest stores it with.
const drawdown = (n?: number) => (n == null ? "-" : n === 0 ? "Rs 0" : `-Rs ${Math.abs(n).toLocaleString("en-IN")}`);
const rs = (n?: number) => (n == null ? "-" : `${n < 0 ? "-" : n > 0 ? "+" : ""}Rs ${Math.abs(n).toLocaleString("en-IN")}`);

export function NautilusBacktests() {
  const [items, setItems] = useState<Backtest[] | null>(null);
  useEffect(() => {
    getIntradayBacktests().then((d) => setItems((d as { backtests: Backtest[] }).backtests)).catch(() => setItems([]));
  }, []);
  if (items === null) return <p className="p-6 text-muted-foreground">Loading...</p>;
  if (!items.length)
    return <p className="p-6 text-muted-foreground">No saved backtests yet. Run <code>python -m india_nt.backtest</code> in the nautilus folder.</p>;
  return (
    <div className="p-6 space-y-6">
      <p className="text-sm text-muted-foreground">
        Intraday backtests replay real Upstox 1-minute candles through the same strategy code that runs live. Swing backtests
        (python -m backend.swing_backtest) use Yahoo daily bars. A negative net after costs means the rule does not pay for its trading costs.
      </p>
      {items.map((b) => (
        <Card key={b.name}>
          <CardHeader className="pb-3">
            <CardTitle className="text-lg">{b.title}</CardTitle>
            <CardDescription>{b.start} to {b.end}. Generated {formatIstDateTime(b.generated)} IST.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="py-1 pr-4">Run</th><th className="pr-4">Trades</th><th className="pr-4">Win rate</th><th className="pr-4">Net after costs</th>
                    <th className="pr-4">Profit factor</th><th className="pr-4">Max drawdown</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(b.results).map(([name, r]) => (
                    <tr key={name} className="border-t border-border">
                      <td className="py-1 pr-4 font-medium">{name}</td>
                      <td className="pr-4">{r.trades}</td>
                      <td className="pr-4">{r.win_rate != null ? `${r.win_rate}%` : "-"}</td>
                      <td className={`pr-4 ${(r.net ?? 0) < 0 ? "text-red-500" : "text-green-500"}`}>{rs(r.net)}</td>
                      <td className="pr-4">{r.profit_factor ?? "-"}</td>
                      <td className="pr-4">{drawdown(r.max_drawdown)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap gap-1">
              {Object.entries(b.results["full period"]?.months ?? {}).map(([m, v]) => (
                <Badge key={m} variant={v < 0 ? "destructive" : "default"}>{m}: {rs(v)}</Badge>
              ))}
            </div>
            <ul className="list-disc pl-5 text-xs text-muted-foreground space-y-0.5">
              {b.limits.map((l) => <li key={l}>{l}</li>)}
            </ul>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
