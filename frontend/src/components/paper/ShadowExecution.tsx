"use client";

/**
 * Live trading, phase 1: shadow mode.
 *
 * Each intraday book is Paper (sandbox only) or Shadow (sandbox, plus a record of
 * the exact order Kite or Upstox would have received: entry, protective stop,
 * stop moves, exit). Nothing is sent to a broker. Live arrives in phase 2.
 */

import { Fragment, useCallback, useEffect, useState } from "react";
import { getExecutionStatus, getShadowOrders, setExecutionBroker, setExecutionLimits, setExecutionMode } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { errorMessage } from "@/lib/utils";
import { formatIstTime } from "@/lib/ist";

type Status = {
  modes: Record<string, string>;
  brokers: Record<string, string>;
  limits: Record<string, number | string[]>;
  entry_orders_today: number;
  open_positions: number;
  realised_today: number;
  live_available: boolean;
};
type ShadowOrder = {
  id: number; ts: string; book: string; trade_ref: string; kind: string; broker: string; instrument: string;
  broker_symbol: string | null; side: string; quantity: number; order_type: string; trigger_price: number | null;
  status: "would_place" | "blocked" | "unmapped"; reason: string | null; note: string | null; payload: Record<string, unknown>;
};

const BOOKS: [string, string][] = [["futures", "Index futures"], ["equity", "Equity intraday"], ["options", "Nifty options"]];
const LIMITS: [string, string][] = [
  ["max_orders_per_day", "Entry orders a day"],
  ["max_open_positions", "Max open positions"],
  ["max_daily_loss", "Max daily loss (Rs)"],
  ["equity_max_order_value", "Max equity order (Rs)"],
  ["futures_max_lots", "Max futures lots"],
  ["options_max_premium", "Max option premium (Rs)"],
];
const STATUS: Record<string, { label: string; tone: string }> = {
  would_place: { label: "would place", tone: "text-green-500" },
  blocked: { label: "blocked by a limit", tone: "text-amber-500" },
  unmapped: { label: "no broker symbol", tone: "text-red-500" },
};

export function ShadowExecution() {
  const [status, setStatus] = useState<Status | null>(null);
  const [orders, setOrders] = useState<ShadowOrder[]>([]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [open, setOpen] = useState<number | null>(null);

  const load = useCallback(() => {
    getExecutionStatus().then((s) => setStatus(s as Status)).catch(() => {});
    getShadowOrders(60).then((d) => setOrders((d as { orders: ShadowOrder[] }).orders)).catch(() => {});
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    try {
      setStatus((await fn()) as Status);
    } catch (e) {
      toast.error(errorMessage(e, "Couldn't save"));
    }
  };

  if (!status) return null;
  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-lg">Live trading readiness</CardTitle>
          <Badge variant="secondary">phase 1: shadow only</Badge>
        </div>
        <CardDescription>
          Shadow mode records the exact order Kite or Upstox would receive for each step (entry, protective stop, stop moves, exit), checked
          against the limits below. Nothing is sent to a broker. Live orders come in phase 2.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="grid gap-2 md:grid-cols-3">
          {BOOKS.map(([book, label]) => (
            <div key={book} className="rounded-md border border-border p-3 space-y-2">
              <div className="font-medium">{label}</div>
              <div className="flex flex-wrap gap-1">
                {["paper", "shadow"].map((m) => (
                  <Button key={m} size="sm" variant={status.modes[book] === m ? "default" : "outline"} onClick={() => act(() => setExecutionMode(book, m))}>
                    {m === "paper" ? "Paper" : "Shadow"}
                  </Button>
                ))}
                <Button size="sm" variant="outline" disabled title="Phase 2">Live</Button>
              </div>
              <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                Broker
                {["kite", "upstox"].map((b) => (
                  <Button key={b} size="sm" variant={status.brokers[book] === b ? "default" : "ghost"} className="h-7" onClick={() => act(() => setExecutionBroker(book, b))}>
                    {b === "kite" ? "Kite" : "Upstox"}
                  </Button>
                ))}
              </div>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap gap-3">
          {LIMITS.map(([k, label]) => (
            <label key={k} className="flex items-center gap-1">
              {label}
              <Input className="h-8 w-24" value={draft[k] ?? String(status.limits[k] ?? "")} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
              {draft[k] != null && (
                <Button size="sm" onClick={() => act(async () => {
                  const r = await setExecutionLimits({ [k]: draft[k] });
                  setDraft((d) => {
                    const next = { ...d };
                    delete next[k];
                    return next;
                  });
                  return r;
                })}>Save</Button>
              )}
            </label>
          ))}
        </div>
        <div className="text-xs text-muted-foreground">
          Today: {status.entry_orders_today} shadow entries, {status.open_positions} open intraday trades, realised Rs{" "}
          {Math.round(status.realised_today).toLocaleString("en-IN")}. Limits stop new entries only: stops and exits always go through.
        </div>

        {orders.length === 0 ? (
          <p className="text-muted-foreground">No shadow orders yet. Switch a book to Shadow and its next trade is recorded here.</p>
        ) : (
          <div className="max-h-96 overflow-auto">
            <table className="w-full text-xs">
              <thead className="text-left text-muted-foreground">
                <tr>
                  <th className="pr-3">Time (IST)</th><th className="pr-3">Book</th><th className="pr-3">Step</th><th className="pr-3">Broker</th>
                  <th className="pr-3">Symbol</th><th className="pr-3">Side</th><th className="pr-3 text-right">Qty</th><th className="pr-3">Type</th>
                  <th className="pr-3 text-right">Trigger</th><th className="pr-3">Result</th><th />
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <Fragment key={o.id}>
                    <tr className="border-t border-border">
                      <td className="pr-3">{formatIstTime(o.ts, { seconds: true })}</td>
                      <td className="pr-3">{o.book}</td>
                      <td className="pr-3">{o.kind.replace("_", " ").toLowerCase()}</td>
                      <td className="pr-3">{o.broker}</td>
                      <td className="pr-3">{o.broker_symbol ?? o.instrument}</td>
                      <td className="pr-3">{o.side}</td>
                      <td className="pr-3 text-right">{o.quantity || "-"}</td>
                      <td className="pr-3">{o.order_type}</td>
                      <td className="pr-3 text-right">{o.trigger_price ?? "-"}</td>
                      <td className={`pr-3 ${STATUS[o.status]?.tone ?? ""}`} title={o.note ?? undefined}>
                        {STATUS[o.status]?.label ?? o.status}{o.status !== "would_place" && o.reason ? `: ${o.reason}` : ""}
                      </td>
                      <td>
                        <button className="text-muted-foreground underline" onClick={() => setOpen(open === o.id ? null : o.id)}>
                          {open === o.id ? "hide" : "request"}
                        </button>
                      </td>
                    </tr>
                    {open === o.id ? (
                      <tr>
                        <td colSpan={11} className="pb-2">
                          <pre className="overflow-x-auto rounded bg-muted p-2 text-[11px]">{JSON.stringify(o.payload, null, 2)}</pre>
                          {o.note ? <div className="text-muted-foreground">{o.note}</div> : null}
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
