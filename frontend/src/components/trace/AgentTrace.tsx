"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { Play, Square, Circle } from "lucide-react";

/**
 * Live trace of a paper-trade run, drawn as a signal-flow graph.
 *
 * Every node and every number on this canvas comes from the backend's
 * /api/trace/ws stream, which narrates the same pipeline the daily runner
 * executes. Nothing here is decorative: if a stage did not report, its node
 * stays dim, and a skipped stock is shown as skipped with its reason.
 */

type StageStatus = "idle" | "running" | "done" | "skipped";

type TraceEvent =
  | { type: "init"; nodes: Record<string, string>; indicator_groups: Record<string, string[]>; universe: string; dry_run: boolean }
  | { type: "stage"; node: string; status: StageStatus; detail?: string; ts: string }
  | { type: "signal"; node: string; ticker: string; group: string; name: string; direction: "BULLISH" | "BEARISH"; weight: number; value?: string }
  | { type: "pick"; node: string; ticker: string; status: "pass" | "skip"; direction?: string; score?: number; aligned?: number; reason?: string }
  | { type: "filled"; node: string; ticker: string; entry_price?: number; trade_id?: number; direction?: string }
  | { type: "complete"; dry_run?: boolean; opened?: number; skipped?: number; error?: boolean }
  | { type: "error"; message: string };

const NODE_ORDER = ["universe", "indicators", "fii_dii", "concentration", "scoring", "gate", "order"] as const;

const NODE_LABELS: Record<string, string> = {
  universe: "Universe",
  indicators: "Indicators",
  fii_dii: "FII / DII flow",
  concentration: "Concentration",
  scoring: "Scoring",
  gate: "Trade gate",
  order: "Paper trade",
};

// Where each node sits on the canvas, in percent. Laid out as a flow that
// widens through the indicators and narrows back to the order.
const NODE_POS: Record<string, { x: number; y: number }> = {
  universe: { x: 8, y: 50 },
  indicators: { x: 30, y: 50 },
  fii_dii: { x: 30, y: 12 },
  concentration: { x: 30, y: 88 },
  scoring: { x: 53, y: 50 },
  gate: { x: 74, y: 50 },
  order: { x: 93, y: 50 },
};

const EDGES: Array<[string, string]> = [
  ["universe", "indicators"],
  ["indicators", "fii_dii"],
  ["fii_dii", "concentration"],
  ["concentration", "scoring"],
  ["scoring", "gate"],
  ["gate", "order"],
];

const GROUP_LABELS: Record<string, string> = {
  "price action": "Price action",
  levels: "Support / resistance",
  momentum: "Momentum",
  trend: "Trend",
  volume: "Volume",
  seasonality: "Seasonality",
  flow: "FII / DII",
  concentration: "Sector",
  other: "Other",
};

function statusRing(status: StageStatus) {
  switch (status) {
    case "running":
      return "ring-2 ring-amber-400 bg-amber-50 dark:bg-amber-950/30 animate-pulse";
    case "done":
      return "ring-2 ring-emerald-500 bg-emerald-50 dark:bg-emerald-950/30";
    case "skipped":
      return "ring-1 ring-muted-foreground/40 bg-muted/40";
    default:
      return "ring-1 ring-border bg-card";
  }
}

function wsBase(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/$/, "");
  const base = configured || `${window.location.protocol}//${window.location.hostname}:8000`;
  const url = new URL(base);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.origin;
}

export function AgentTrace() {
  const [universe, setUniverse] = useState<"nifty50" | "nifty100" | "bse250">("nifty100");
  const [allowTrades, setAllowTrades] = useState(false);
  const [running, setRunning] = useState(false);
  const [stages, setStages] = useState<Record<string, { status: StageStatus; detail?: string }>>({});
  const [groupHits, setGroupHits] = useState<Record<string, number>>({});
  const [picks, setPicks] = useState<Array<{ ticker: string; status: string; score?: number; reason?: string }>>([]);
  const [filled, setFilled] = useState<Array<{ ticker: string; entry_price?: number }>>([]);
  const [log, setLog] = useState<string[]>([]);
  const [summary, setSummary] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const stop = useCallback(() => {
    wsRef.current?.close();
    wsRef.current = null;
    setRunning(false);
  }, []);

  useEffect(() => () => wsRef.current?.close(), []);

  const start = useCallback(() => {
    stop();
    setStages({});
    setGroupHits({});
    setPicks([]);
    setFilled([]);
    setLog([]);
    setSummary(null);
    setError(null);
    setRunning(true);

    const url = `${wsBase()}/api/trace/ws?universe=${universe}&dry_run=${allowTrades ? "0" : "1"}`;
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onmessage = (raw) => {
      let event: TraceEvent;
      try {
        event = JSON.parse(raw.data) as TraceEvent;
      } catch {
        return;
      }

      switch (event.type) {
        case "init":
          setLog((l) => [...l, `Scanning ${event.universe}${event.dry_run ? " (dry run)" : " — will open paper trades"}`]);
          break;
        case "stage":
          setStages((s) => ({ ...s, [event.node]: { status: event.status, detail: event.detail } }));
          if (event.detail) setLog((l) => [...l, `${NODE_LABELS[event.node] ?? event.node}: ${event.detail}`]);
          break;
        case "signal":
          setGroupHits((g) => ({ ...g, [event.group]: (g[event.group] ?? 0) + 1 }));
          break;
        case "pick":
          setPicks((p) => [...p, { ticker: event.ticker, status: event.status, score: event.score, reason: event.reason }]);
          break;
        case "filled":
          setFilled((f) => [...f, { ticker: event.ticker, entry_price: event.entry_price }]);
          break;
        case "complete":
          setRunning(false);
          setSummary(
            event.error
              ? "Run failed"
              : event.dry_run
                ? `Dry run finished — ${event.opened} would open, ${event.skipped} skipped. Nothing written.`
                : `Run finished — ${event.opened} paper trades opened, ${event.skipped} skipped.`,
          );
          break;
        case "error":
          setError(event.message);
          setRunning(false);
          break;
      }
    };

    ws.onerror = () => {
      setError("Could not reach the backend at port 8000.");
      setRunning(false);
    };
    ws.onclose = () => setRunning(false);
  }, [universe, allowTrades, stop]);

  const nodeStatus = (node: string): StageStatus => stages[node]?.status ?? "idle";

  const activeGroups = useMemo(
    () => Object.entries(groupHits).sort((a, b) => b[1] - a[1]),
    [groupHits],
  );

  return (
    <div className="space-y-4">
      {/* Controls */}
      <Card>
        <CardContent className="p-4 flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">Universe</span>
            <select
              className="text-sm rounded-md border border-border bg-background px-2 py-1"
              value={universe}
              onChange={(e) => setUniverse(e.target.value as typeof universe)}
              disabled={running}
            >
              <option value="nifty50">Nifty 50</option>
              <option value="nifty100">Nifty 100</option>
              <option value="bse250">BSE 250</option>
            </select>
          </div>

          <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
            <input
              type="checkbox"
              checked={allowTrades}
              onChange={(e) => setAllowTrades(e.target.checked)}
              disabled={running}
            />
            Write real paper trades (off = dry run)
          </label>

          {running ? (
            <Button size="sm" variant="outline" onClick={stop}>
              <Square className="h-3.5 w-3.5 mr-1.5" /> Stop
            </Button>
          ) : (
            <Button size="sm" onClick={start}>
              <Play className="h-3.5 w-3.5 mr-1.5" /> Run trace
            </Button>
          )}

          {summary && <span className="text-xs text-muted-foreground">{summary}</span>}
          {error && <span className="text-xs text-red-600">{error}</span>}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 xl:grid-cols-[2fr_1fr] gap-4">
        {/* The graph */}
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Pipeline</CardTitle>
          </CardHeader>
          <CardContent className="p-4">
            <div className="relative w-full" style={{ aspectRatio: "16 / 8" }}>
              <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" preserveAspectRatio="none">
                {EDGES.map(([from, to]) => {
                  const a = NODE_POS[from];
                  const b = NODE_POS[to];
                  const done = nodeStatus(to) === "done" || nodeStatus(to) === "running";
                  return (
                    <line
                      key={`${from}-${to}`}
                      x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                      stroke="currentColor"
                      strokeWidth={done ? 0.6 : 0.3}
                      className={done ? "text-emerald-500/70" : "text-border"}
                      vectorEffect="non-scaling-stroke"
                    />
                  );
                })}
              </svg>

              {NODE_ORDER.map((node) => {
                const pos = NODE_POS[node];
                const status = nodeStatus(node);
                return (
                  <div
                    key={node}
                    className={cn(
                      "absolute -translate-x-1/2 -translate-y-1/2 rounded-lg px-2.5 py-1.5 text-center transition-all",
                      statusRing(status),
                    )}
                    style={{ left: `${pos.x}%`, top: `${pos.y}%` }}
                  >
                    <div className="text-[11px] font-semibold leading-tight">{NODE_LABELS[node]}</div>
                    {stages[node]?.detail && (
                      <div className="text-[9px] text-muted-foreground leading-tight max-w-[110px] truncate">
                        {stages[node].detail}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Which indicators actually fired — the "what is it looking at" row */}
            <div className="mt-3 flex flex-wrap gap-1.5">
              {Object.keys(GROUP_LABELS).map((group) => {
                const hits = groupHits[group] ?? 0;
                return (
                  <span
                    key={group}
                    className={cn(
                      "text-[10px] rounded-full px-2 py-0.5 ring-1",
                      hits > 0
                        ? "bg-emerald-50 text-emerald-700 ring-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300"
                        : "text-muted-foreground ring-border",
                    )}
                  >
                    {GROUP_LABELS[group]}{hits > 0 ? ` · ${hits}` : ""}
                  </span>
                );
              })}
            </div>
          </CardContent>
        </Card>

        {/* Decisions + log */}
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle className="text-sm">Decisions</CardTitle></CardHeader>
            <CardContent className="p-4 space-y-1.5 max-h-64 overflow-auto">
              {picks.length === 0 && <p className="text-xs text-muted-foreground">No picks yet.</p>}
              {picks.map((p, i) => (
                <div key={`${p.ticker}-${i}`} className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-mono">{p.ticker}</span>
                  {p.status === "pass" ? (
                    <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 text-[10px]">
                      pass {p.score != null ? `· ${p.score}` : ""}
                    </Badge>
                  ) : (
                    <span className="text-muted-foreground text-[10px] text-right">{p.reason}</span>
                  )}
                </div>
              ))}
              {filled.length > 0 && (
                <div className="pt-2 mt-2 border-t border-border space-y-1">
                  {filled.map((f, i) => (
                    <div key={`${f.ticker}-${i}`} className="flex items-center justify-between text-xs">
                      <span className="font-mono">{f.ticker}</span>
                      <span className="text-emerald-600">entry {f.entry_price ?? "—"}</span>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-sm">Live log</CardTitle></CardHeader>
            <CardContent className="p-4">
              <div className="font-mono text-[10px] leading-relaxed max-h-64 overflow-auto space-y-0.5">
                {log.length === 0 && <p className="text-muted-foreground">Press Run trace to stream a real run.</p>}
                {log.map((line, i) => (
                  <div key={i} className="flex gap-1.5">
                    <Circle className="h-1.5 w-1.5 mt-1 shrink-0 text-emerald-500" />
                    <span>{line}</span>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </div>
      </div>

      {activeGroups.length > 0 && (
        <p className="text-[11px] text-muted-foreground">
          Indicator groups that fired this run: {activeGroups.map(([g, n]) => `${GROUP_LABELS[g] ?? g} (${n})`).join(", ")}.
        </p>
      )}
    </div>
  );
}
