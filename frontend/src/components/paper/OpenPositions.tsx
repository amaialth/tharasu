"use client";

import { useEffect, useState } from "react";
import { getIntradayPositions } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

type Pos = {
  id: string; book: string; instrument: string; side: "LONG" | "SHORT"; units: number; entry: number; mark: number | null; stop: number | null; target: number | null;
  unrealized: number | null; pnl_pct?: number; to_stop_pct?: number; to_target_pct?: number; entry_ts: string | null; tracked: boolean;
};
type Data = { live: boolean; age: number | null; positions: Pos[]; unrealized_total: number; realised_today: Record<string, number>; realised_total: number };

const rs = (n: number | null | undefined) => (n == null ? "-" : `${n < 0 ? "-" : n > 0 ? "+" : ""}Rs ${Math.abs(Math.round(n)).toLocaleString("en-IN")}`);
const px = (n: number | null | undefined) => (n == null ? "-" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const col = (n: number | null | undefined) => ((n ?? 0) < 0 ? "text-red-500" : (n ?? 0) > 0 ? "text-green-500" : "");
const BOOK: Record<string, string> = { futures: "Futures", equity: "Equity", options: "Options", hedges: "Hedge" };
const name = (id: string) => id.replace(/\.(NSE|NFO)$/, "");
const time = (ts: string | null) => (ts ? new Date(ts).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) : "-");

export function OpenPositions() {
  const [d, setD] = useState<Data | null>(null);
  useEffect(() => {
    const load = () => getIntradayPositions().then((x) => setD(x as Data)).catch(() => setD(null));
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  if (!d) return <p className="p-6 text-muted-foreground">Loading positions...</p>;
  const total = d.unrealized_total + d.realised_total;
  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-lg">Open positions (paper)</CardTitle>
          <Badge variant={d.live ? "default" : "destructive"}>{d.live ? "live" : "node down: prices are stale"}</Badge>
        </div>
        <CardDescription>
          Prices from the node&apos;s own marks, refreshed every 3 s. Profit and loss is before fees. Times are IST.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap gap-x-8 gap-y-1 text-sm">
          <span>Open P&amp;L <b className={col(d.unrealized_total)}>{rs(d.unrealized_total)}</b></span>
          <span>Closed today <b className={col(d.realised_total)}>{rs(d.realised_total)}</b></span>
          <span>Day total <b className={col(total)}>{rs(total)}</b></span>
        </div>
        {d.positions.length === 0 ? (
          <p className="text-sm text-muted-foreground">No open positions.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="py-1 pr-3">Book</th><th className="pr-3">Instrument</th><th className="pr-3">Side</th><th className="pr-3 text-right">Qty</th>
                  <th className="pr-3 text-right">Entry</th><th className="pr-3 text-right">Live price</th><th className="pr-3 text-right">P&amp;L</th>
                  <th className="pr-3 text-right">P&amp;L %</th><th className="pr-3 text-right">Stop</th><th className="pr-3 text-right">Target</th><th className="pr-3">Since</th>
                </tr>
              </thead>
              <tbody>
                {d.positions.map((p) => (
                  <tr key={p.id} className="border-t border-border">
                    <td className="py-1 pr-3">{BOOK[p.book] ?? p.book}</td>
                    <td className="pr-3 font-medium">{name(p.instrument)}</td>
                    <td className="pr-3"><Badge variant={p.side === "LONG" ? "default" : "secondary"}>{p.side}</Badge></td>
                    <td className="pr-3 text-right">{p.units}</td>
                    <td className="pr-3 text-right">{px(p.entry)}</td>
                    <td className="pr-3 text-right font-medium">{px(p.mark)}</td>
                    <td className={`pr-3 text-right font-medium ${col(p.unrealized)}`}>{rs(p.unrealized)}</td>
                    <td className={`pr-3 text-right ${col(p.pnl_pct)}`}>{p.pnl_pct != null ? `${p.pnl_pct}%` : "-"}</td>
                    <td className="pr-3 text-right">{px(p.stop)}{p.to_stop_pct != null && <span className="text-xs text-muted-foreground"> ({p.to_stop_pct}% away)</span>}</td>
                    <td className="pr-3 text-right">{px(p.target)}{p.to_target_pct != null && <span className="text-xs text-muted-foreground"> ({p.to_target_pct}% away)</span>}</td>
                    <td className="pr-3">{time(p.entry_ts)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
