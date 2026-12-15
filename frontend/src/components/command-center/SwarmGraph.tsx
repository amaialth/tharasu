"use client";

/**
 * Neural-swarm topology, rendered with react-force-graph-2d.
 *
 * The library does the force simulation and the canvas; this component only
 * supplies the drawing (glow, ring, colour by node kind) and the live layer:
 *
 *   * an EDGE_HANDOFF becomes a particle travelling along that exact edge,
 *     driven by `linkDirectionalParticles` on the link the event names;
 *   * the target node's outer ring pulses for the duration of the handoff.
 *
 * Nothing here invents an edge. A link is in the topology because the backend
 * declared it, and a particle fires because a run emitted the handoff — the
 * canvas never animates to look busy.
 *
 * Loaded with next/dynamic and ssr:false by the page, because the library
 * touches `window` at import time.
 */

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ForceGraphMethods, NodeObject, LinkObject } from "react-force-graph-2d";
import type { SwarmEvent, TopologyEdge, TopologyNode } from "@/lib/commandCenterTypes";

// The library is browser-only: importing it during SSR breaks the build.
const ForceGraph2D = dynamic(() => import("react-force-graph-2d"), { ssr: false });

const COLORS = {
  deterministic: "#38BDF8",
  llm: "#A855F7",
} as const;

const AMBER = "#F59E0B";
const PULSE_MS = 900;

interface GraphNode extends TopologyNode {
  x?: number;
  y?: number;
  /** Wall-clock ms until which the node's outer ring is lit. */
  pulseUntil?: number;
}

interface GraphLink {
  source: string | GraphNode | undefined;
  target: string | GraphNode | undefined;
  kind: string;
  /** 1 while a handoff is travelling this link, 0 otherwise. */
  particles?: number;
}

/** A link endpoint is an id before the simulation runs and a node after. */
function endpointId(value: unknown): string {
  if (typeof value === "string" || typeof value === "number") return String(value);
  const id = (value as { id?: string | number } | null | undefined)?.id;
  return id == null ? "" : String(id);
}

export function SwarmGraph({
  nodes,
  edges,
  events,
  selected,
  onSelect,
}: {
  nodes: TopologyNode[];
  edges: TopologyEdge[];
  events: SwarmEvent[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  // The library types its ref against its own NodeObject/LinkObject wrappers,
  // not our interfaces, so the ref is declared in those terms.
  const graphRef = useRef<
    ForceGraphMethods<NodeObject, LinkObject> | undefined
  >(undefined);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [pulses, setPulses] = useState<Record<string, number>>({});

  // The graph keeps its own mutable copies (positions, particle counts), so the
  // data object is built once and then edited in place rather than re-created
  // on every frame — re-creating it resets the simulation and the layout jumps.
  const graphData = useMemo(
    () => ({
      nodes: nodes.map((n) => ({ ...n })) as GraphNode[],
      links: edges.map((e) => ({
        source: e.source,
        target: e.target,
        kind: e.kind,
        particles: 0,
      })) as GraphLink[],
    }),
    [nodes, edges],
  );

  // Size the canvas to its pane instead of guessing a height.
  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setSize({ width: Math.max(Math.round(width), 0), height: Math.max(Math.round(height), 0) });
    });
    observer.observe(element);
    const rect = element.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      setSize({ width: Math.round(rect.width), height: Math.round(rect.height) });
    }
    return () => observer.disconnect();
  }, []);

  // A handoff lights its edge and rings its target. Cleared after the pulse so
  // the graph settles back to "idle" instead of staying lit forever.
  const lastSeq = useRef(0);
  useEffect(() => {
    const fresh = events.filter((e) => e.seq > lastSeq.current);
    if (!fresh.length) return;
    lastSeq.current = fresh[fresh.length - 1].seq;

    const handoffs = fresh.filter(
      (e) => e.type === "EDGE_HANDOFF" && e.source && e.target,
    );
    if (!handoffs.length) return;

    const until = Date.now() + PULSE_MS;
    const lit = new Set<string>();
    for (const handoff of handoffs) {
      const targetId = handoff.target as string;
      lit.add(targetId);
      const node = graphData.nodes.find((n) => n.id === targetId);
      if (node) node.pulseUntil = until;
      const link = graphData.links.find(
        (l) => endpointId(l.source) === handoff.source && endpointId(l.target) === targetId,
      );
      if (link) link.particles = 2;
    }
    // State updates go in timer callbacks, not the effect body: a synchronous
    // setState here re-renders the graph again straight away.
    const lightUp = setTimeout(() => {
      setPulses((prev) => {
        const next = { ...prev };
        lit.forEach((id) => (next[id] = until));
        return next;
      });
    }, 0);

    const timer = setTimeout(() => {
      for (const link of graphData.links) link.particles = 0;
      for (const node of graphData.nodes) node.pulseUntil = undefined;
      setPulses({});
    }, PULSE_MS);
    return () => {
      clearTimeout(lightUp);
      clearTimeout(timer);
    };
  }, [events, graphData]);

  // Give the cluster room. The graph's default charge force is weak enough that
  // sixteen nodes settle on top of each other at the centre of the pane, which
  // is what looked like an empty canvas: it was a real graph, drawn at 66x59px.
  // Re-tune whenever the pane is resized, because the layout is in graph units.
  useEffect(() => {
    const graph = graphRef.current;
    if (!graph) return;
    const span = Math.min(size.width, size.height) || 320;
    graph.d3Force("charge")?.strength?.(-Math.max(320, span * 1.6));
    graph.d3Force("link")?.distance?.(Math.max(70, span * 0.32));
  }, [graphData, size.width, size.height]);

  // Fit the settled layout to the pane, but never zoom *in* past the pane: a
  // fit that runs on every engine stop kept scaling the graph down to a dot.
  const fitted = useRef(false);
  const handleEngineStop = useCallback(() => {
    const graph = graphRef.current;
    if (!graph || fitted.current) return;
    fitted.current = true;
    graph.zoomToFit(300, 56);
  }, []);

  const paintNode = useCallback(
    (rawNode: NodeObject, ctx: CanvasRenderingContext2D, scale: number) => {
      const node = rawNode as GraphNode;
      const colour = COLORS[node.kind as keyof typeof COLORS] ?? COLORS.deterministic;
      const isSelected = selected === node.id;
      const ringing = pulses[node.id] != null && Date.now() < (pulses[node.id] ?? 0);
      const x = node.x ?? 0;
      const y = node.y ?? 0;
      const radius = 7;

      if (ringing || isSelected) {
        ctx.strokeStyle = isSelected ? AMBER : `${colour}88`;
        ctx.lineWidth = (isSelected ? 2 : 1.4) / scale;
        ctx.beginPath();
        ctx.arc(x, y, radius + (ringing ? 6 : 5), 0, Math.PI * 2);
        ctx.stroke();
      }

      const halo = ctx.createRadialGradient(x, y, 0, x, y, radius * 2.4);
      halo.addColorStop(0, `${colour}55`);
      halo.addColorStop(1, `${colour}00`);
      ctx.fillStyle = halo;
      ctx.beginPath();
      ctx.arc(x, y, radius * 2.4, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#0C111C";
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = colour;
      ctx.lineWidth = 1.6 / scale;
      ctx.stroke();

      // Labels are drawn in screen space so they stay legible when zoomed out.
      const fontSize = Math.max(9 / scale, 2.4);
      ctx.font = `${fontSize}px ui-monospace, SFMono-Regular, Menlo, monospace`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillStyle = isSelected ? "#E2E8F0" : "#94A3B8";
      const label = node.label.length > 20 ? `${node.label.slice(0, 19)}…` : node.label;
      ctx.fillText(label.toUpperCase(), x, y + radius + 3 / scale);
    },
    [pulses, selected],
  );

  return (
    <div ref={containerRef} className="relative h-full w-full">
      {size.width > 0 && size.height > 0 ? (
        <ForceGraph2D
          ref={graphRef}
          graphData={graphData}
          width={size.width}
          height={size.height}
          backgroundColor="#0C111C"
          nodeId="id"
          nodeRelSize={5}
          nodeCanvasObject={paintNode}
          // "replace", not the default "after": otherwise the library also
          // paints its own blue circle underneath our glow.
          nodeCanvasObjectMode={() => "replace"}
          nodeColor={(node) => COLORS[(node as GraphNode).kind] ?? COLORS.deterministic}
          nodePointerAreaPaint={(rawNode, colour, ctx) => {
            const node = rawNode as GraphNode;
            ctx.fillStyle = colour;
            ctx.beginPath();
            ctx.arc(node.x ?? 0, node.y ?? 0, 12, 0, Math.PI * 2);
            ctx.fill();
          }}
          onNodeClick={(node) => onSelect(String(node.id))}
          linkColor={(link) =>
            selected == null ||
            endpointId(link.source) === selected ||
            endpointId(link.target) === selected
              ? "rgba(56,189,248,0.28)"
              : "rgba(30,41,59,0.55)"
          }
          linkWidth={(link) =>
            selected != null &&
            (endpointId(link.source) === selected || endpointId(link.target) === selected)
              ? 1.4
              : 0.7
          }
          linkDirectionalParticles="particles"
          linkDirectionalParticleWidth={3.4}
          linkDirectionalParticleSpeed={0.012}
          linkDirectionalParticleColor={() => AMBER}
          // Settle the layout before the first paint, so the opening frame is
          // already spread out instead of sixteen nodes on one point.
          warmupTicks={120}
          cooldownTicks={220}
          onEngineStop={handleEngineStop}
          d3AlphaDecay={0.022}
          d3VelocityDecay={0.32}
        />
      ) : null}
    </div>
  );
}
