"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { Play, Pause, SkipBack, SkipForward, Radio } from "lucide-react";

/**
 * Live neural-network view of the Deep Analysis multi-agent run.
 *
 * Every node and edge is fed by /api/agent-graph/ws/{run_id}: the backend
 * publishes NODE_STARTED / NODE_COMPLETED / EDGE_MESSAGE / GUARDRAIL_VERDICT /
 * ORDER_ROUTED as the orchestrator actually executes, naming the langgraph node
 * that ran. Nothing here animates on a timer — a pulse means a real event
 * arrived.
 *
 * Colours carry meaning and are not decoration:
 *   cyan    — scripted / deterministic module
 *   violet  — LLM agent
 *   emerald — approved
 *   rose    — blocked or rejected
 */

type NodeKind = "deterministic" | "llm";
type Status = "idle" | "active" | "approved" | "rejected";

type GraphNode = { id: string; label: string; kind: NodeKind };
type GraphEdge = { source: string; target: string; kind: "flow" | "debate" };

type GraphEvent = {
  run_id?: string;
  timestamp?: string;
  event_type: string;
  source_node?: string;
  target_node?: string;
  status?: Status;
  mode?: string;
  metrics?: { latency_ms?: number; tokens_used?: number; confidence?: number };
  payload_summary?: string;
  full_reasoning?: unknown;
};

const KIND_STYLE: Record<NodeKind, { ring: string; text: string; glow: string; label: string }> = {
  deterministic: {
    ring: "ring-sky-400/70",
    text: "text-sky-300",
    glow: "shadow-[0_0_18px_-2px_rgba(56,189,248,0.55)]",
    label: "Scripted",
  },
  llm: {
    ring: "ring-violet-400/70",
    text: "text-violet-300",
    glow: "shadow-[0_0_18px_-2px_rgba(168,85,247,0.55)]",
    label: "LLM agent",
  },
};

// Percent positions on a fixed canvas. Laid out so the four analysts sit in a
// row, the debate is a ring in the middle, and the deterministic tail is on
// the right — the same order the orchestrator executes.
const POS: Record<string, { x: number; y: number }> = {
  market_data: { x: 6, y: 50 },
  indicators: { x: 17, y: 50 },
  market_analyst: { x: 30, y: 16 },
  news_analyst: { x: 30, y: 38 },
  social_analyst: { x: 30, y: 62 },
  fundamentals_analyst: { x: 30, y: 84 },
  bull_researcher: { x: 46, y: 34 },
  bear_researcher: { x: 46, y: 66 },
  research_manager: { x: 58, y: 50 },
  trader_decider: { x: 69, y: 50 },
  aggressive_analyst: { x: 79, y: 26 },
  neutral_analyst: { x: 79, y: 50 },
  conservative_analyst: { x: 79, y: 74 },
  portfolio_manager: { x: 88, y: 50 },
  risk_guardrail: { x: 95, y: 28 },
  broker_router: { x: 95, y: 72 },
};

function wsBase(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/$/, "");
  const base = configured || `${window.location.protocol}//${window.location.hostname}:8000`;
  const url = new URL(base);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.origin;
}

type Props = {
  /** run_id published by the analysis endpoint; empty until a run starts. */
  runId: string | null;
};

/**
 * A new run_id must start from empty state, not inherit the previous run's
 * colours. Keying on the run does that without clearing state inside an effect.
 */
export function AgentGraph({ runId }: Props) {
  return <AgentGraphView key={runId ?? "none"} runId={runId} />;
}

function AgentGraphView({ runId }: Props) {
  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [statuses, setStatuses] = useState<Record<string, Status>>({});
  const [pulses, setPulses] = useState<Array<{ id: number; source: string; target: string; at: number }>>([]);
  const [events, setEvents] = useState<GraphEvent[]>([]);
  const [mode, setMode] = useState<string>("PAPER");
  const [connected, setConnected] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [scrub, setScrub] = useState<number | null>(null); // null = live
  const wsRef = useRef<WebSocket | null>(null);
  const pulseId = useRef(0);

  const applyEvent = useCallback((event: GraphEvent) => {
    setEvents((e) => [...e, event]);
    if (event.status) {
      setStatuses((s) => ({ ...s, [event.source_node ?? ""]: event.status as Status }));
    }
    if (event.event_type === "EDGE_MESSAGE" && event.source_node && event.target_node) {
      pulseId.current += 1;
      const id = pulseId.current;
      setPulses((p) => [...p, { id, source: event.source_node!, target: event.target_node!, at: Date.now() }]);
      // A pulse is a visual flash, not state: drop it after the animation.
      setTimeout(() => setPulses((p) => p.filter((x) => x.id !== id)), 900);
    }
    if (event.mode) setMode(event.mode);
  }, []);

  useEffect(() => {
    if (!runId) return;
    wsRef.current?.close();

    const ws = new WebSocket(`${wsBase()}/api/agent-graph/ws/${runId}`);
    wsRef.current = ws;
    ws.onopen = () => setConnected(true);
    ws.onmessage = (raw) => {
      let msg: GraphEvent & { type?: string; nodes?: GraphNode[]; edges?: GraphEdge[]; mode?: string };
      try {
        msg = JSON.parse(raw.data);
      } catch {
        return;
      }
      if (msg.type === "topology") {
        setNodes(msg.nodes ?? []);
        setEdges(msg.edges ?? []);
        if (msg.mode) setMode(msg.mode);
        return;
      }
      if (msg.type === "ping") return;
      applyEvent(msg as GraphEvent);
    };
    ws.onclose = () => setConnected(false);

    return () => {
      ws.close();
      wsRef.current = null;
      setConnected(false);
    };
  }, [runId, applyEvent]);

  // Scrubbing replays recorded events up to a point instead of the live tail.
  const shown = useMemo(
    () => (scrub === null ? events : events.slice(0, scrub + 1)),
    [events, scrub],
  );

  const viewStatuses = useMemo(() => {
    if (scrub === null) return statuses;
    const acc: Record<string, Status> = {};
    for (const e of shown) if (e.status) acc[e.source_node ?? ""] = e.status;
    return acc;
  }, [scrub, statuses, shown]);

  const selectedEvent = useMemo(
    () => (selected ? [...shown].reverse().find((e) => e.source_node === selected) : undefined),
    [selected, shown],
  );

  const nodeById = useMemo(() => Object.fromEntries(nodes.map((n) => [n.id, n])), [nodes]);

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[3fr_1fr] gap-4">
      <Card className="bg-[#090D16] ring-white/10">
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle className="text-sm text-slate-200">Agent network</CardTitle>
          <div className="flex items-center gap-2">
            <Badge
              className={cn(
                "text-[10px]",
                mode === "LIVE"
                  ? "bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40"
                  : "bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/40",
              )}
            >
              {mode} MODE
            </Badge>
            <span className={cn("flex items-center gap-1 text-[10px]", connected ? "text-emerald-400" : "text-slate-500")}>
              <Radio className="h-3 w-3" /> {connected ? "live" : runId ? "connecting" : "no run"}
            </span>
          </div>
        </CardHeader>
        <CardContent className="p-3">
          {!runId && (
            <p className="text-xs text-slate-400 p-4">
              Start a Deep Analysis run — the graph draws itself from that run&apos;s events.
            </p>
          )}

          <div className="relative w-full" style={{ aspectRatio: "16 / 9" }}>
            <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" preserveAspectRatio="none">
              {edges.map((e, i) => {
                const a = POS[e.source];
                const b = POS[e.target];
                if (!a || !b) return null;
                const active = (viewStatuses[e.target] ?? "idle") !== "idle";
                const isDebate = e.kind === "debate";
                return (
                  <line
                    key={i}
                    x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                    stroke={active ? (isDebate ? "rgba(168,85,247,0.55)" : "rgba(56,189,248,0.5)") : "rgba(148,163,184,0.14)"}
                    strokeWidth={0.5}
                    strokeDasharray={isDebate ? "1.5 1" : undefined}
                    vectorEffect="non-scaling-stroke"
                  />
                );
              })}

              {/* Travelling pulse for each EDGE_MESSAGE */}
              {pulses.map((p) => {
                const a = POS[p.source];
                const b = POS[p.target];
                if (!a || !b) return null;
                return (
                  <circle key={p.id} r={0.9} fill="#38BDF8" vectorEffect="non-scaling-stroke">
                    <animate attributeName="cx" from={a.x} to={b.x} dur="0.8s" fill="freeze" />
                    <animate attributeName="cy" from={a.y} to={b.y} dur="0.8s" fill="freeze" />
                    <animate attributeName="opacity" from="1" to="0.2" dur="0.8s" fill="freeze" />
                  </circle>
                );
              })}
            </svg>

            {nodes.map((n) => {
              const pos = POS[n.id];
              if (!pos) return null;
              const st = viewStatuses[n.id] ?? "idle";
              const style = KIND_STYLE[n.kind];
              return (
                <button
                  key={n.id}
                  onClick={() => setSelected(n.id)}
                  className={cn(
                    "absolute -translate-x-1/2 -translate-y-1/2 rounded-md px-2 py-1 text-[9px] leading-tight transition-all duration-200",
                    "bg-[#111827]/90 ring-1 backdrop-blur",
                    st === "idle" ? "ring-slate-600/50 opacity-60" : `${style.ring} ${style.glow}`,
                    st === "active" && "animate-pulse",
                    st === "approved" && "ring-emerald-400/80 shadow-[0_0_18px_-2px_rgba(16,185,129,0.6)]",
                    st === "rejected" && "ring-rose-500/80 shadow-[0_0_18px_-2px_rgba(244,63,94,0.6)]",
                    selected === n.id && "ring-2",
                  )}
                  style={{ left: `${pos.x}%`, top: `${pos.y}%` }}
                  title={`${n.label} — ${style.label}`}
                >
                  <span className={cn("font-medium", n.kind === "llm" ? "text-violet-200" : "text-sky-200")}>
                    {n.label}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Playback */}
          <div className="flex items-center gap-2 mt-2 px-1">
            <Button size="sm" variant="ghost" className="text-slate-300 h-7 px-2"
              onClick={() => setScrub((s) => Math.max(0, (s ?? events.length - 1) - 1))}
              disabled={events.length === 0}>
              <SkipBack className="h-3.5 w-3.5" />
            </Button>
            <Button size="sm" variant="ghost" className="text-slate-300 h-7 px-2"
              onClick={() => setScrub((s) => (s === null ? null : Math.min(events.length - 1, s + 1)))}
              disabled={events.length === 0 || scrub === null}>
              <SkipForward className="h-3.5 w-3.5" />
            </Button>
            <Button size="sm" variant="ghost" className="text-slate-300 h-7 px-2"
              onClick={() => setScrub(null)}>
              {scrub === null ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
            </Button>
            <span className="text-[10px] text-slate-500">
              {scrub === null ? `${events.length} events` : `step ${scrub + 1} of ${events.length}`}
            </span>
          </div>
        </CardContent>
      </Card>

      {/* Inspector */}
      <Card className="bg-[#111827] ring-white/10">
        <CardHeader>
          <CardTitle className="text-sm text-slate-200">Inspector</CardTitle>
        </CardHeader>
        <CardContent className="p-4 space-y-3 text-xs text-slate-300">
          {!selected && <p className="text-slate-500">Click a node to see what it did.</p>}
          {selected && (
            <>
              <div>
                <div className="font-semibold text-slate-100">{nodeById[selected]?.label ?? selected}</div>
                <div className="text-[10px] text-slate-500">
                  {nodeById[selected]?.kind === "llm" ? "LLM agent (non-deterministic)" : "Scripted module (deterministic)"}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] text-slate-500">Status</span>
                <Badge className="text-[10px] bg-slate-700/60 text-slate-200">{viewStatuses[selected] ?? "idle"}</Badge>
              </div>
              {selectedEvent?.metrics && (
                <div className="grid grid-cols-2 gap-1 text-[10px] text-slate-400">
                  {selectedEvent.metrics.latency_ms != null && <span>latency {selectedEvent.metrics.latency_ms} ms</span>}
                  {selectedEvent.metrics.tokens_used != null && <span>tokens {selectedEvent.metrics.tokens_used}</span>}
                  {selectedEvent.metrics.confidence != null && <span>confidence {selectedEvent.metrics.confidence}</span>}
                </div>
              )}
              {selectedEvent?.payload_summary && (
                <div>
                  <div className="text-[10px] text-slate-500 mb-1">Last output</div>
                  <p className="text-[11px] leading-relaxed text-slate-300">{selectedEvent.payload_summary}</p>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* Event ticker */}
      <Card className="xl:col-span-2 bg-[#0B1220] ring-white/10">
        <CardContent className="p-3">
          <div className="max-h-40 overflow-auto font-mono text-[10px] space-y-0.5">
            {shown.length === 0 && <p className="text-slate-500">No events yet.</p>}
            {shown.slice(-200).map((e, i) => (
              <div key={i} className="flex gap-2">
                <span className="text-slate-600 shrink-0">{e.timestamp?.slice(11) ?? ""}</span>
                <span
                  className={cn(
                    "shrink-0 w-[132px]",
                    e.event_type === "GUARDRAIL_VERDICT"
                      ? e.status === "approved" ? "text-emerald-400" : "text-rose-400"
                      : e.event_type === "ORDER_ROUTED"
                        ? "text-sky-400"
                        : "text-violet-300",
                  )}
                >
                  {e.event_type}
                </span>
                <span className="text-slate-400 truncate">
                  {e.source_node}
                  {e.target_node ? ` → ${e.target_node}` : ""}
                  {e.payload_summary ? ` · ${e.payload_summary}` : ""}
                </span>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
