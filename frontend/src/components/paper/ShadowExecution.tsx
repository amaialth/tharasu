"use client";

/**
 * Live trading, phase 1: shadow mode.
 *
 * Each intraday book is Paper (simulated fills only), Shadow (plus a record of
 * the exact order Kite or Upstox would have received: entry, protective stop,
 * stop moves, exit) or Sandbox (shadow, and an Upstox book also sends each order
 * to Upstox's sandbox, which is not a trading account, and shows Upstox's answer).
 * Live (phase 2) also places REAL Kite orders for that book, at the live size caps, but only on a day it
 * was armed by typing LIVE, with Kite logged in for the day. The kill switch disarms everything and
 * closes what the app opened at Kite.
 */

import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { armLive, checkLivePositions, clearSandboxToken, disarmLive, getExecutionStatus, getShadowOrders, killLive, setExecutionBroker, setExecutionLimits, setExecutionMode, setSandboxToken } from "@/lib/api";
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
  sandbox_token?: { configured: boolean; masked?: string | null; expires?: string | null; expired?: boolean };
  live?: {
    armed: Record<string, boolean>; kite_logged_in_today: boolean; killed_today: boolean; static_ip_note: string;
    halt?: { at: string; reason: string } | null;
    last_check?: { at: string; ok: boolean | null; checked: number; mismatches: { symbol: string; app: number; kite: number }[]; error: string | null } | null;
  };
  kill_report?: { cancelled: string[]; closed: string[]; errors: string[] };
};
type ShadowOrder = {
  id: number; ts: string; book: string; trade_ref: string; kind: string; broker: string; instrument: string;
  broker_symbol: string | null; side: string; quantity: number; order_type: string; trigger_price: number | null;
  status: "would_place" | "blocked" | "unmapped"; reason: string | null; note: string | null; payload: Record<string, unknown>;
  sandbox_status?: "queued" | "accepted" | "rejected" | "error" | "not_sent" | null; sandbox_message?: string | null;
  sandbox_order_id?: string | null;
  live_status?: "queued" | "filled" | "placed" | "rejected" | "not_sent" | "error" | null; live_message?: string | null;
  live_order_id?: string | null;
};

const BOOKS: [string, string][] = [["futures", "Index futures"], ["equity", "Equity intraday"], ["options", "Nifty options"]];
const LIMITS: [string, string][] = [
  ["max_orders_per_day", "Entry orders a day"],
  ["max_open_positions", "Max open positions"],
  ["max_daily_loss", "Max daily loss (Rs)"],
  ["equity_max_order_value", "Max equity order (Rs)"],
  ["futures_max_lots", "Max futures lots"],
  ["options_max_premium", "Max option premium (Rs)"],
  ["live_equity_max_qty", "Live: shares per order"],
  ["live_futures_max_lots", "Live: futures lots"],
  ["live_options_max_lots", "Live: option lots"],
];
const MODES: [string, string][] = [["paper", "Paper"], ["shadow", "Shadow"], ["sandbox", "Sandbox"], ["live", "Live"]];
const LIVE: Record<string, { label: string; tone: string }> = {
  queued: { label: "sending", tone: "text-muted-foreground" },
  filled: { label: "filled", tone: "text-green-500" },
  placed: { label: "placed", tone: "text-green-500" },
  rejected: { label: "rejected", tone: "text-red-500" },
  error: { label: "error", tone: "text-amber-500" },
  not_sent: { label: "not sent", tone: "text-muted-foreground" },
};
const SANDBOX: Record<string, { label: string; tone: string }> = {
  queued: { label: "sending", tone: "text-muted-foreground" },
  accepted: { label: "accepted", tone: "text-green-500" },
  rejected: { label: "rejected", tone: "text-red-500" },
  error: { label: "error", tone: "text-amber-500" },
  not_sent: { label: "not sent", tone: "text-muted-foreground" },
};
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
  const [token, setToken] = useState("");
  const [armText, setArmText] = useState<Record<string, string>>({});
  const [killText, setKillText] = useState("");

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
          <Badge variant="secondary">phase 2: live with Kite</Badge>
          {status.live && Object.values(status.live.armed).some(Boolean) ? <Badge variant="destructive">LIVE ORDERS ARMED</Badge> : null}
        </div>
        <CardDescription>
          Shadow mode records the exact order Kite or Upstox would receive for each step (entry, protective stop, stop moves, exit), checked
          against the limits below. Sandbox does the same and, for a book set to Upstox, also sends each order to Upstox&apos;s sandbox, a test
          system separate from your trading account, and shows whether Upstox accepted it. Live places real Kite orders for that book at
          the live size caps below, only on a day you armed it by typing LIVE and with Kite logged in for the day.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="grid gap-2 md:grid-cols-3">
          {BOOKS.map(([book, label]) => (
            <div key={book} className="rounded-md border border-border p-3 space-y-2">
              <div className="font-medium">{label}</div>
              <div className="flex flex-wrap gap-1">
                {MODES.map(([m, label]) => (
                  <Button key={m} size="sm" variant={status.modes[book] === m ? "default" : "outline"} onClick={() => act(() => setExecutionMode(book, m))}>
                    {label}
                  </Button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                Broker
                {["kite", "upstox"].map((b) => (
                  <Button key={b} size="sm" variant={status.brokers[book] === b ? "default" : "ghost"} className="h-7" onClick={() => act(() => setExecutionBroker(book, b))}>
                    {b === "kite" ? "Kite" : "Upstox"}
                  </Button>
                ))}
              </div>
              {status.modes[book] === "sandbox" && status.brokers[book] !== "upstox" ? (
                <div className="text-xs text-amber-500">Kite has no sandbox: this book records shadow orders only.</div>
              ) : null}
              {status.modes[book] === "live" ? (
                status.live?.armed[book] ? (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-medium text-red-500">Armed for today: real Kite orders</span>
                    <Button size="sm" variant="outline" className="h-7" onClick={() => act(() => disarmLive(book))}>Disarm</Button>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center gap-1 text-xs">
                    <span className="text-muted-foreground">Not armed: type LIVE to send real orders today</span>
                    <Input className="h-7 w-20" value={armText[book] ?? ""} onChange={(e) => setArmText({ ...armText, [book]: e.target.value })} />
                    <Button size="sm" variant="destructive" className="h-7" disabled={(armText[book] ?? "") !== "LIVE"}
                      onClick={() => act(async () => {
                        const r = await armLive(book, armText[book] ?? "");
                        setArmText({ ...armText, [book]: "" });
                        return r;
                      })}>Arm</Button>
                  </div>
                )
              ) : null}
            </div>
          ))}
        </div>

        {status.live ? (
          <div className="rounded-md border border-border p-3 space-y-2 text-xs">
            <div className="font-medium">Live checks</div>
            <div className={status.live.kite_logged_in_today ? "text-green-500" : "text-red-500"}>
              {status.live.kite_logged_in_today ? "Kite is logged in for today." : "Kite isn't logged in for today. Log in before arming: "}
              {!status.live.kite_logged_in_today ? <Link className="underline" href="/equity-portfolio-analysis">Connect Kite for Today</Link> : null}
            </div>
            <div className="text-muted-foreground">{status.live.static_ip_note}</div>
            {status.live.killed_today ? <div className="text-red-500">The kill switch was used today: live orders stay off until tomorrow.</div> : null}
            {status.live.halt ? <div className="font-medium text-red-500">Halted: {status.live.halt.reason}</div> : null}
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-muted-foreground">
                Position check (every minute while live):{" "}
                {!status.live.last_check
                  ? "not run yet"
                  : status.live.last_check.ok === true
                    ? `matches Kite, ${status.live.last_check.checked} checked at ${formatIstTime(status.live.last_check.at, { seconds: true })}`
                    : status.live.last_check.ok === false
                      ? `${status.live.last_check.mismatches.length} mismatch(es) at ${formatIstTime(status.live.last_check.at, { seconds: true })}`
                      : status.live.last_check.error ?? "couldn't run"}
              </span>
              <Button size="sm" variant="outline" className="h-7" onClick={() => act(checkLivePositions)}>Check now</Button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span>Kill switch: disarms every book, cancels the app&apos;s open Kite orders and closes its Kite positions. Type STOP</span>
              <Input className="h-7 w-20" value={killText} onChange={(e) => setKillText(e.target.value)} />
              <Button size="sm" variant="destructive" className="h-7" disabled={killText !== "STOP"} onClick={() => act(async () => {
                const r = (await killLive(killText)) as Status;
                setKillText("");
                const k = r.kill_report;
                if (k) {
                  toast.message(`Kill switch: ${k.cancelled.length} orders cancelled, ${k.closed.length} positions closed`
                    + (k.errors.length ? `, ${k.errors.length} problems: ${k.errors.join("; ")}` : ""));
                }
                return r;
              })}>Stop everything</Button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-medium">Upstox sandbox token</span>
          {status.sandbox_token?.configured ? (
            <>
              <span className="text-muted-foreground">
                saved {status.sandbox_token.masked ?? ""}
                {status.sandbox_token.expires ? `, expires ${status.sandbox_token.expires}` : ""}
              </span>
              {status.sandbox_token.expired ? <span className="text-red-500">expired: save a new one</span> : null}
              <Button size="sm" variant="ghost" className="h-7" onClick={() => act(clearSandboxToken)}>Remove</Button>
            </>
          ) : (
            <span className="text-muted-foreground">not saved. Create a sandbox app at Upstox, generate its token (valid 30 days) and paste it here.</span>
          )}
          <Input className="h-8 w-64" type="password" placeholder="Paste sandbox token" value={token} onChange={(e) => setToken(e.target.value)} />
          {token ? (
            <Button size="sm" onClick={() => act(async () => {
              const r = await setSandboxToken(token);
              setToken("");
              return r;
            })}>Save</Button>
          ) : null}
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
                  <th className="pr-3 text-right">Trigger</th><th className="pr-3">Result</th><th className="pr-3">Upstox sandbox</th><th className="pr-3">Kite live</th><th />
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
                      <td className={`pr-3 ${o.sandbox_status ? SANDBOX[o.sandbox_status]?.tone ?? "" : ""}`} title={o.sandbox_message ?? undefined}>
                        {o.sandbox_status ? SANDBOX[o.sandbox_status]?.label ?? o.sandbox_status : "-"}
                        {o.sandbox_status === "rejected" && o.sandbox_message ? `: ${o.sandbox_message}` : ""}
                      </td>
                      <td className={`pr-3 ${o.live_status ? LIVE[o.live_status]?.tone ?? "" : ""}`} title={o.live_message ?? undefined}>
                        {o.live_status ? LIVE[o.live_status]?.label ?? o.live_status : "-"}
                        {o.live_status && o.live_status !== "queued" && o.live_message ? `: ${o.live_message}` : ""}
                      </td>
                      <td>
                        <button className="text-muted-foreground underline" onClick={() => setOpen(open === o.id ? null : o.id)}>
                          {open === o.id ? "hide" : "request"}
                        </button>
                      </td>
                    </tr>
                    {open === o.id ? (
                      <tr>
                        <td colSpan={13} className="pb-2">
                          <pre className="overflow-x-auto rounded bg-muted p-2 text-[11px]">{JSON.stringify(o.payload, null, 2)}</pre>
                          {o.note ? <div className="text-muted-foreground">{o.note}</div> : null}
                          {o.sandbox_message ? (
                            <div className="text-muted-foreground">
                              Upstox sandbox: {o.sandbox_message}{o.sandbox_order_id ? ` (order ${o.sandbox_order_id})` : ""}
                            </div>
                          ) : null}
                          {o.live_message ? (
                            <div className="text-muted-foreground">
                              Kite live: {o.live_message}{o.live_order_id ? ` (order ${o.live_order_id})` : ""}
                            </div>
                          ) : null}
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
