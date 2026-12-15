"use client";

/**
 * Mission Control: the whole swarm on one screen.
 *
 * One feed (`useSwarmFeed`) drives all six panels, so no two panes can disagree
 * about what the run just did. The page is dark-only and fixed to the viewport:
 * a command centre that scrolls is a command centre you have to scroll away
 * from the thing you are watching.
 */

import { useState } from "react";
import Link from "next/link";
import { NeuralNetwork } from "@/components/command-center/NeuralNetwork";
import { MissionScene } from "@/components/command-center/scene/MissionScene";
import {
  ConvictionPane,
  DebatePane,
  InspectorPane,
  OrdersPane,
  PnlPane,
  RiskPane,
  RosterPane,
} from "@/components/command-center/Panels";
import { Pane, Tag } from "@/components/command-center/Pane";
import { useSwarmFeed } from "@/lib/useSwarmFeed";

const CONNECTION_TONE: Record<string, "emerald" | "amber" | "crimson"> = {
  live: "emerald",
  connecting: "amber",
  reconnecting: "amber",
  offline: "crimson",
};

export function CommandCenter() {
  const { bootstrap, events, connection, error, nodeStats, simulate, resetSession } =
    useSwarmFeed();
  const [selected, setSelected] = useState<string | null>("portfolio_manager");
  const [symbol, setSymbol] = useState("RELIANCE.NS");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  // The full-screen scene is the default; Details brings back every panel.
  const [view, setView] = useState<"scene" | "details">("scene");

  const session = bootstrap?.session;
  // The agent graph has no token accounting, so "0" would be a claim we
  // cannot support. Show what is measured, and say so when nothing is.
  const tokenLabel = session?.measured
    ? (session.tokens ?? 0).toLocaleString("en-IN")
    : "not measured";

  const runSimulation = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const result = await simulate(symbol);
      setNotice(`run ${result.run_id.slice(0, 16)} started — frames are arriving on the stream`);
    } catch (e) {
      setNotice(`simulation refused: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  if (view === "scene") {
    return (
      <MissionScene
        bootstrap={bootstrap}
        events={events}
        nodeStats={nodeStats}
        connection={connection}
        simulate={simulate}
        onDetails={() => setView("details")}
      />
    );
  }

  return (
    <div className="flex h-[calc(100vh-0px)] flex-col gap-2 bg-[#06090F] p-2 font-mono text-[#CBD5E1]">
      {/* ------------------------------------------------ global telemetry bar */}
      <header className="flex h-12 shrink-0 items-center gap-3 rounded-sm border border-[#1E293B] bg-[#0C111C] px-3">
        <div className="flex items-baseline gap-2">
          <span className="text-[11px] font-semibold tracking-[0.2em] text-[#E2E8F0]">
            {bootstrap?.system.name ?? "INDIA-TRADING-AGENT"}
          </span>
          <span className="text-[10px] tracking-[0.16em] text-[#38BDF8]">
            {"// "}{bootstrap?.system.title ?? "SWARM COMMAND"}
          </span>
        </div>

        <div className="flex items-center gap-1">
          <input
            value={symbol}
            onChange={(e) => setSymbol(e.target.value.toUpperCase())}
            spellCheck={false}
            className="w-32 rounded-sm border border-[#1E293B] bg-[#080C14] px-2 py-1 text-[10px] text-[#F59E0B] outline-none focus:border-[#38BDF8]/60"
            aria-label="Symbol to simulate"
          />
          <button
            onClick={runSimulation}
            disabled={busy}
            className="rounded-sm border border-[#F59E0B]/50 px-2 py-1 text-[10px] uppercase tracking-wider text-[#F59E0B] disabled:opacity-40"
          >
            {busy ? "running" : "simulate"}
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          <span
            className="h-2 w-2 rounded-full"
            style={{
              background:
                connection === "live" ? "#10B981" : connection === "offline" ? "#F43F5E" : "#F59E0B",
            }}
          />
          <span className="text-[9px] uppercase tracking-[0.16em] text-[#64748B]">
            SSE {connection}
          </span>
        </div>

        <div className="ml-auto flex items-center gap-2">
          <span className="text-[9px] uppercase tracking-[0.16em] text-[#64748B]">
            tokens {tokenLabel}
          </span>
          <span className="text-[9px] uppercase tracking-[0.16em] text-[#64748B]">
            runs {session?.runs ?? 0}
          </span>
          <span className="text-[9px] uppercase tracking-[0.16em] text-[#64748B]">
            cost {bootstrap?.session.cost_usd != null ? `$${bootstrap.session.cost_usd}` : "—"}
          </span>
          <button
            onClick={async () => {
              setNotice(null);
              try {
                await resetSession();
                setNotice("session reset — panels now show only what happens from here");
              } catch (e) {
                setNotice(`reset failed: ${(e as Error).message}`);
              }
            }}
            className="rounded-sm border border-[#1E293B] px-2 py-1 text-[9px] uppercase tracking-wider text-[#64748B] hover:text-[#94A3B8]"
          >
            new session
          </button>
          <button
            onClick={() => setView("scene")}
            className="rounded-sm border border-[#38BDF8]/40 px-2 py-1 text-[9px] uppercase tracking-wider text-[#38BDF8]"
          >
            scene
          </button>
          <Link
            href="/trace"
            className="rounded-sm border border-[#1E293B] px-2 py-1 text-[9px] uppercase tracking-wider text-[#64748B] hover:text-[#94A3B8]"
          >
            replay
          </Link>
          {/* There is no live order path, so only PAPER can be shown as active. */}
          <Tag tone="emerald">{bootstrap?.environments[0]?.label ?? "PAPER TRADING"}</Tag>
        </div>
      </header>

      {notice ? (
        <div className="shrink-0 rounded-sm border border-[#1E293B] bg-[#0C111C] px-3 py-1 text-[10px] text-[#94A3B8]">
          {notice}
        </div>
      ) : null}
      {error ? (
        <div className="shrink-0 rounded-sm border border-[#F43F5E]/40 bg-[#0C111C] px-3 py-1 text-[10px] text-[#F43F5E]">
          feed error: {error}
        </div>
      ) : null}

      {/* ------------------------------------------------------- bento grid */}
      <div className="grid min-h-0 flex-1 grid-cols-12 grid-rows-[minmax(0,1.45fr)_minmax(0,0.95fr)_minmax(0,0.62fr)] gap-2">
        <Pane
          index="01"
          title="Neural Swarm Topology"
          className="col-span-8 row-span-1"
          right={
            <div className="flex items-center gap-1">
              <Tag tone="cyan">script</Tag>
              <Tag tone="violet">model</Tag>
            </div>
          }
          bodyClassName="relative overflow-hidden"
        >
          {bootstrap ? (
            <NeuralNetwork
              nodes={bootstrap.topology.nodes}
              edges={bootstrap.topology.edges}
              events={events}
              nodeStats={nodeStats}
              selected={selected}
              onSelect={setSelected}
            />
          ) : (
            <div className="flex h-full items-center justify-center text-[10px] text-[#475569]">
              loading topology…
            </div>
          )}
          <div className="pointer-events-none absolute bottom-1 left-2 text-[9px] text-[#475569]">
            click a neuron to inspect it · amber bursts and flares = a real run · faint slate drift = idle
          </div>
        </Pane>

        <div className="col-span-4 row-span-1 min-h-0">
          <InspectorPane
            bootstrap={bootstrap}
            selected={selected}
            nodeStats={nodeStats}
            events={events}
          />
        </div>

        <div className="col-span-4 row-span-2 min-h-0">
          <RosterPane nodeStats={nodeStats} selected={selected} onSelect={setSelected} />
        </div>

        <div className="col-span-4 row-span-2 min-h-0">
          <DebatePane events={events} />
        </div>

        <div className="col-span-4 row-span-2 min-h-0">
          <RiskPane bootstrap={bootstrap} events={events} />
        </div>

        <div className="col-span-4 row-span-1 min-h-0">
          <ConvictionPane events={events} nodeStats={nodeStats} />
        </div>
        <div className="col-span-4 row-span-1 min-h-0">
          <PnlPane positions={bootstrap?.open_positions ?? []} />
        </div>
        <div className="col-span-4 row-span-1 min-h-0">
          <OrdersPane events={events} />
        </div>
      </div>

      <footer className="shrink-0 rounded-sm border border-[#1E293B] bg-[#0C111C] px-3 py-1 text-[9px] leading-relaxed text-[#475569]">
        Paper trading only: no order method exists in this app, so every routed
        order reads PAPER. “Not applicable” risk checks are listed rather than
        ticked — a green tick for a check that never runs would be a lie.
      </footer>
    </div>
  );
}
