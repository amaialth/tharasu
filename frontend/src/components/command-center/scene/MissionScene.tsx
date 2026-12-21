"use client";

/**
 * Mission control as one full-screen scene: the neural network is the picture,
 * and everything else floats over it only when it matters.
 *
 *   top line      name, LIVE/IDLE with a run timer, cost, full screen, Details
 *   centre        the network, with what each agent says floating out of its neuron
 *   right         new paper positions pop up, then settle into the live table
 *   bottom        the stage strip lights up as a run moves through it
 *   decision      when the run routes its paper decision, a big BUY/HOLD/SELL card, then a corner chip
 *   side panel    click a neuron: its prompt, skill and numbers
 *
 * Live only: it shows real analyses (started from Analyze) and the paper books
 * as they happen. There's no simulate button and no replay.
 */

import { APP_NAME } from "@/lib/brand";
import { useEffect, useMemo, useRef, useState } from "react";
import { NeuralNetwork } from "@/components/command-center/NeuralNetwork";
import { InspectorPane } from "@/components/command-center/Panels";
import { TradeTape } from "@/components/command-center/scene/TradeTape";
import type { NodeStat } from "@/lib/useSwarmFeed";
import type { Bootstrap, SwarmEvent } from "@/lib/commandCenterTypes";

const STAGES: { label: string; nodes: string[] }[] = [
  { label: "Data", nodes: ["market_data", "indicators"] },
  { label: "Analysts", nodes: ["market_analyst", "social_analyst", "news_analyst", "fundamentals_analyst"] },
  { label: "Bull vs bear", nodes: ["bull_researcher", "bear_researcher", "research_manager"] },
  { label: "Trader", nodes: ["trader_decider"] },
  { label: "Risk debate", nodes: ["aggressive_analyst", "neutral_analyst", "conservative_analyst"] },
  { label: "Decision", nodes: ["portfolio_manager", "risk_guardrail", "broker_router"] },
];
const LIVE_MS = 10_000;
const REVEAL_MS = 7000;

function useClock(ms: number): number {
  const [now, setNow] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}


const decisionOf = (e: SwarmEvent): string | null => {
  const fromDetail = (e.detail_payload as { signal?: unknown } | undefined)?.signal;
  if (typeof fromDetail === "string" && fromDetail) return fromDetail.toUpperCase();
  const m = /\b(BUY|SELL|HOLD|OVERWEIGHT|UNDERWEIGHT)\b/i.exec(e.summary ?? "");
  return m ? m[1].toUpperCase() : null;
};
const DECISION_COLOUR: Record<string, string> = { BUY: "#10B981", OVERWEIGHT: "#10B981", SELL: "#F43F5E", UNDERWEIGHT: "#F43F5E", HOLD: "#F59E0B" };

function latestDecision(events: SwarmEvent[]) {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type === "ORDER_EVENT" || (e.type === "NODE_STATE" && e.source === "risk_guardrail")) {
      const d = decisionOf(e);
      if (d) {
        const conf = [...events].reverse().find((x) => x.source === "portfolio_manager" && x.confidence != null)?.confidence ?? null;
        return { signal: d, ticker: e.ticker ?? "", at: Date.parse(e.timestamp), confidence: conf };
      }
    }
  }
  return null;
}

export function MissionScene({
  bootstrap,
  events,
  nodeStats,
  connection,
  onDetails,
  onTerminal,
}: {
  bootstrap: Bootstrap | null;
  events: SwarmEvent[];
  nodeStats: Record<string, NodeStat>;
  connection: string;
  onDetails: () => void;
  onTerminal?: () => void;
}) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const now = useClock(500);


  // Is a run in progress, and since when?
  const live = useMemo(() => {
    const last = events[events.length - 1];
    if (!last || !now) return null;
    const at = Date.parse(last.timestamp);
    if (!(now - at < LIVE_MS)) return null;
    const runId = last.run_id;
    const first = events.find((e) => e.run_id === runId);
    return { runId, ticker: last.ticker ?? first?.ticker ?? "", since: first ? Date.parse(first.timestamp) : at };
  }, [events, now]);

  // Which stages the latest run has reached.
  const stages = useMemo(() => {
    const last = [...events].reverse().find((e) => e.run_id);
    const run = last?.run_id;
    const runEvents = run ? events.filter((e) => e.run_id === run) : [];
    const touched = new Set(runEvents.flatMap((e) => [e.source, e.target]).filter(Boolean) as string[]);
    const latest = runEvents[runEvents.length - 1]?.source ?? "";
    return STAGES.map((s) => ({
      label: s.label,
      reached: s.nodes.some((n) => touched.has(n)),
      current: s.nodes.includes(latest) && !!live,
    }));
  }, [events, live]);

  // The latest routed paper decision.
  const decision = useMemo(() => latestDecision(events), [events]);
  const revealing = decision && now && now - decision.at < REVEAL_MS;

  const lastOrder = useMemo(() => [...events].reverse().find((e) => e.type === "ORDER_EVENT") ?? null, [events]);


  const elapsed = live && now ? Math.max(0, Math.round((now - live.since) / 1000)) : 0;

  return (
    <div ref={rootRef} className="relative h-[calc(100vh-0px)] w-full overflow-hidden bg-[#05080F] font-mono text-[#CBD5E1]">
      {/* The network is the whole background. */}
      <div className="absolute inset-0">
        {bootstrap ? (
          <NeuralNetwork
            nodes={bootstrap.topology.nodes}
            edges={bootstrap.topology.edges}
            events={events}
            nodeStats={nodeStats}
            selected={selected}
            onSelect={setSelected}
            scene
          />
        ) : (
          <div className="flex h-full items-center justify-center text-[11px] text-[#475569]">loading the network…</div>
        )}
      </div>

      {/* Top line: no boxes, just text on the dark. */}
      <div className="absolute left-0 right-0 top-0 z-20 flex flex-wrap items-center gap-x-5 gap-y-2 bg-gradient-to-b from-[#05080F] via-[#05080F]/70 to-transparent px-5 pb-6 pt-3 text-[11px] uppercase tracking-[0.18em]">
        <span className="text-[12px] font-semibold tracking-[0.24em] text-[#E2E8F0]">{APP_NAME}</span>
        <span className={live ? "text-[#F43F5E]" : "text-[#475569]"}>
          {live ? `● live · ${live.ticker || "run"} · ${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}` : `○ idle · feed ${connection}`}
        </span>
        <span className="text-[#475569]">
          runs {bootstrap?.session.runs ?? 0} · cost {bootstrap?.session.cost_usd != null ? `$${bootstrap.session.cost_usd}` : "not measured"}
        </span>
        {!live ? (
          <span className="normal-case tracking-normal text-[#475569]">
            runs you start on Analyze, and the intraday paper trades, show up here as they happen
          </span>
        ) : null}
        <span className="ml-auto flex items-center gap-3">
          <button
            onClick={() => (document.fullscreenElement ? document.exitFullscreen() : rootRef.current?.requestFullscreen())}
            className="text-[#64748B] hover:text-[#CBD5E1]"
          >
            ⛶ full screen
          </button>
          {onTerminal ? <button onClick={onTerminal} className="text-[#64748B] hover:text-[#CBD5E1]">▦ terminal</button> : null}
          <button onClick={onDetails} className="text-[#64748B] hover:text-[#CBD5E1]">☰ details</button>
        </span>
      </div>

      {/* New positions pop up, then join the table. */}
      <TradeTape />

      {/* Decision reveal, then a corner chip. */}
      {decision && revealing ? (
        <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center">
          <div
            className="animate-in fade-in-0 zoom-in-75 duration-700 rounded-2xl border bg-[#05080F]/80 px-12 py-8 text-center backdrop-blur-md"
            style={{ borderColor: `${DECISION_COLOUR[decision.signal] ?? "#94A3B8"}99`, boxShadow: `0 0 80px ${DECISION_COLOUR[decision.signal] ?? "#94A3B8"}55` }}
          >
            <div className="text-[11px] uppercase tracking-[0.3em] text-[#64748B]">paper decision{decision.ticker ? ` · ${decision.ticker}` : ""}</div>
            <div className="mt-2 text-6xl font-bold tracking-[0.12em]" style={{ color: DECISION_COLOUR[decision.signal] ?? "#E2E8F0" }}>
              {decision.signal}
            </div>
            <div className="mt-2 text-[11px] text-[#94A3B8]">
              {decision.confidence != null ? `confidence ${Math.round(decision.confidence * (decision.confidence <= 1 ? 100 : 1))}%` : "no confidence reported"} · no real order is placed
            </div>
          </div>
        </div>
      ) : null}

      {/* Bottom: stage strip and corner chips. */}
      <div className="absolute bottom-0 left-0 right-0 z-20 flex items-center gap-4 bg-gradient-to-t from-[#05080F] to-transparent px-5 pb-3 pt-8 text-[11px] uppercase tracking-[0.18em]">
        <div className="flex items-center gap-1">
          {stages.map((s, i) => (
            <span key={s.label} className="flex items-center gap-1">
              <span
                className={s.current ? "animate-pulse" : ""}
                style={{ color: s.current ? "#F59E0B" : s.reached ? "#38BDF8" : "#334155" }}
              >
                {s.reached ? "●" : "○"} {s.label}
              </span>
              {i < stages.length - 1 ? <span className="text-[#1E293B]">──</span> : null}
            </span>
          ))}
        </div>
        <span className="ml-auto flex items-center gap-4 text-[#64748B]">
          {decision && !revealing ? (
            <span style={{ color: DECISION_COLOUR[decision.signal] ?? "#94A3B8" }}>
              last decision {decision.signal}{decision.ticker ? ` · ${decision.ticker}` : ""}
            </span>
          ) : null}
          {lastOrder ? <span>last order · {lastOrder.mode} · {(lastOrder.summary ?? "").slice(0, 40)}</span> : null}
        </span>
      </div>

      {/* Side panel for the clicked neuron. */}
      {selected ? (
        <div className="animate-in slide-in-from-left-8 fade-in-0 duration-300 absolute bottom-14 left-4 top-24 z-30 w-[min(460px,40vw)] overflow-hidden rounded-xl border border-white/10 bg-[#060A12]/90 backdrop-blur-md">
          <button onClick={() => setSelected(null)} className="absolute right-3 top-2 z-10 text-[11px] text-[#64748B] hover:text-[#E2E8F0]" aria-label="Close">
            ✕
          </button>
          <InspectorPane bootstrap={bootstrap} selected={selected} nodeStats={nodeStats} events={events} />
        </div>
      ) : null}
    </div>
  );
}
