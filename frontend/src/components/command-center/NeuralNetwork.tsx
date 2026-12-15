"use client";

/**
 * The agent swarm drawn as a live neural network, on a plain <canvas>.
 *
 * Nodes sit in layers, left to right, in the order a run moves through them
 * (data → analysts → bull/bear debate → research manager → trader → risk debate
 * → portfolio manager → guardrail → router), so the picture reads like a
 * network firing forward rather than a hairball.
 *
 * Two kinds of motion, kept visibly apart, because this page promises never to
 * look busy when nothing is happening:
 *
 *   * live    every EDGE_HANDOFF from a real run sends a bright amber burst along
 *             that edge and the receiving node fires (a shockwave and a flare);
 *             a node with a recent NODE_STATE of ACTIVE glows and spins while it
 *             works; DEBATE_MSG flickers the bull/bear link; RISK_CHECK flashes
 *             the guardrail green or red. The corner badge reads LIVE.
 *   * ambient with no run, faint slate sparks drift forward and the nodes
 *             breathe. They're drawn dim and the badge reads IDLE, so nobody
 *             mistakes them for work. prefers-reduced-motion turns them off.
 */

import { useEffect, useRef, useState } from "react";
import type { SwarmEvent, TopologyEdge, TopologyNode } from "@/lib/commandCenterTypes";

type NodeStat = { state: string; lastAt: string };

const LAYER: Record<string, number> = {
  market_data: 0,
  indicators: 1,
  market_analyst: 2,
  social_analyst: 2,
  news_analyst: 2,
  fundamentals_analyst: 2,
  bull_researcher: 3,
  bear_researcher: 3,
  research_manager: 4,
  trader_decider: 5,
  aggressive_analyst: 6,
  neutral_analyst: 6,
  conservative_analyst: 6,
  portfolio_manager: 7,
  risk_guardrail: 8,
  broker_router: 9,
};

const KIND_RGB: Record<string, [number, number, number]> = {
  deterministic: [56, 189, 248], // cyan: scripts
  llm: [168, 85, 247], // violet: models
};
const AMBER: [number, number, number] = [245, 158, 11];
const EMERALD: [number, number, number] = [16, 185, 129];
const CRIMSON: [number, number, number] = [244, 63, 94];
const AMBIENT: [number, number, number] = [100, 116, 139];

const LIVE_WINDOW_MS = 10_000; // a run counts as live while events arrive within this
const ACTIVE_WINDOW_MS = 60_000; // a node's ACTIVE state counts for this long
const TRAVEL_MS = 900; // a handoff spark's trip along an edge

type P = { x: number; y: number };
type Caption = { node: string; text: string; born: number; rgb: [number, number, number] };
const CAPTION_MS = 5000;
const GENERIC = /^(step complete|.* handed off to .*|indicators ready|routing to .*)$/i;
type Spark = { from: string; to: string; born: number; life: number; rgb: [number, number, number]; size: number; alpha: number; offset: number };
type Fire = { at: number; rgb: [number, number, number] };

const rgba = ([r, g, b]: [number, number, number], a: number) => `rgba(${r},${g},${b},${a})`;

function curve(a: P, b: P, bend: number): [P, P, P] {
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 1;
  return [a, { x: mx - (dy / len) * bend, y: my + (dx / len) * bend }, b];
}

function along([a, c, b]: [P, P, P], t: number): P {
  const u = 1 - t;
  return { x: u * u * a.x + 2 * u * t * c.x + t * t * b.x, y: u * u * a.y + 2 * u * t * c.y + t * t * b.y };
}

export function NeuralNetwork({
  nodes,
  edges,
  events,
  nodeStats,
  selected,
  onSelect,
  scene = false,
}: {
  nodes: TopologyNode[];
  edges: TopologyEdge[];
  events: SwarmEvent[];
  nodeStats: Record<string, NodeStat>;
  selected: string | null;
  onSelect: (id: string) => void;
  /** Full-screen Mission control: bigger neurons, captions of what agents say, risk dots. */
  scene?: boolean;
}) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  // Everything the frame loop reads lives in refs, so drawing never re-renders React.
  const props = useRef({ nodes, edges, nodeStats, selected, onSelect, scene });
  const captions = useRef<Caption[]>([]);
  const riskDots = useRef<Record<string, { ok: boolean; at: number }>>({});
  const sparks = useRef<Spark[]>([]);
  const fires = useRef<Record<string, Fire>>({});
  const debateUntil = useRef(0);
  const lastLiveAt = useRef(0);
  const liveTicker = useRef<string>("");
  const hover = useRef<string | null>(null);
  const positions = useRef<Record<string, P>>({});
  const lastSeq = useRef(0);

  useEffect(() => {
    props.current = { nodes, edges, nodeStats, selected, onSelect, scene };
  }, [nodes, edges, nodeStats, selected, onSelect, scene]);

  // Size the canvas to its pane.
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setSize({ width: Math.max(Math.round(width), 0), height: Math.max(Math.round(height), 0) });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Turn new feed events into sparks and fires.
  useEffect(() => {
    const fresh = events.filter((e) => e.seq > lastSeq.current);
    if (!fresh.length) return;
    lastSeq.current = fresh[fresh.length - 1].seq;
    const now = performance.now();
    for (const e of fresh) {
      const age = Date.now() - Date.parse(e.timestamp);
      if (Number.isFinite(age) && age > LIVE_WINDOW_MS) continue; // replayed backlog: don't animate history
      lastLiveAt.current = now;
      if (e.ticker) liveTicker.current = e.ticker;
      // What the agent said, floated out of its neuron like a subtitle. Generic
      // bookkeeping lines ("step complete") are left out.
      const said = (e.summary ?? "").trim();
      if (e.source && said && !GENERIC.test(said) && (e.type === "DEBATE_MSG" || e.type === "NODE_STATE" || e.type === "RISK_CHECK")) {
        const text = said.length > 90 ? `${said.slice(0, 89)}…` : said;
        captions.current = [...captions.current.filter((c) => c.node !== e.source), {
          node: e.source, text, born: now, rgb: e.type === "DEBATE_MSG" ? AMBER : KIND_RGB[e.node_kind ?? ""] ?? KIND_RGB.deterministic,
        }].slice(-4);
      }
      if (e.type === "RISK_CHECK" && e.check_id) {
        riskDots.current[e.check_id] = { ok: (e.status ?? "").toUpperCase() !== "REJECTED", at: now };
      }
      if (e.type === "EDGE_HANDOFF" && e.source && e.target) {
        for (let i = 0; i < 5; i++) {
          sparks.current.push({ from: e.source, to: e.target, born: now + i * 70, life: TRAVEL_MS, rgb: AMBER, size: 3.2 - i * 0.35, alpha: 1, offset: 0 });
        }
        fires.current[e.target] = { at: now + TRAVEL_MS, rgb: AMBER };
      } else if (e.type === "NODE_STATE" && e.source) {
        fires.current[e.source] = { at: now, rgb: KIND_RGB[e.node_kind ?? ""] ?? KIND_RGB.deterministic };
      } else if (e.type === "DEBATE_MSG") {
        debateUntil.current = now + 1500;
      } else if (e.type === "RISK_CHECK") {
        const vetoed = (e.status ?? "").toUpperCase() === "REJECTED";
        fires.current.risk_guardrail = { at: now, rgb: vetoed ? CRIMSON : EMERALD };
      } else if (e.type === "ORDER_EVENT") {
        fires.current.broker_router = { at: now, rgb: EMERALD };
      }
    }
  }, [events]);

  // The frame loop.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || size.width === 0 || size.height === 0) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = size.width * dpr;
    canvas.height = size.height * dpr;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    let raf = 0;
    let lastAmbient = 0;
    // A fixed scatter of faint "neurons" in the background, for depth.
    const dust = Array.from({ length: 70 }, () => ({ x: Math.random(), y: Math.random(), p: Math.random() * Math.PI * 2 }));

    const layout = () => {
      const { nodes } = props.current;
      const W = size.width;
      const H = size.height;
      const padX = Math.max(40, W * 0.06);
      const padY = 34;
      const known = nodes.map((n) => LAYER[n.id] ?? 10);
      const maxLayer = Math.max(...known, 1);
      const byLayer: Record<number, TopologyNode[]> = {};
      nodes.forEach((n, i) => (byLayer[known[i]] ??= []).push(n));
      const out: Record<string, P> = {};
      Object.entries(byLayer).forEach(([layer, list]) => {
        const x = padX + (Number(layer) / maxLayer) * (W - 2 * padX);
        list.forEach((n, i) => {
          const y = list.length === 1 ? H / 2 : padY + (i / (list.length - 1)) * (H - 2 * padY);
          out[n.id] = { x, y };
        });
      });
      positions.current = out;
      return out;
    };

    const frame = (now: number) => {
      const { nodes, edges, nodeStats, selected } = props.current;
      const pos = layout();
      const W = size.width;
      const H = size.height;
      const live = now - lastLiveAt.current < LIVE_WINDOW_MS && lastLiveAt.current > 0;
      const t = now / 1000;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Background.
      ctx.globalCompositeOperation = "source-over";
      const bg = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.max(W, H) * 0.7);
      bg.addColorStop(0, "#0F172A");
      bg.addColorStop(1, "#05080F");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, W, H);
      for (const d of dust) {
        const a = 0.06 + 0.05 * Math.sin(t * 0.8 + d.p);
        ctx.fillStyle = `rgba(148,163,184,${reduced ? 0.06 : a})`;
        ctx.fillRect(d.x * W, d.y * H, 1.2, 1.2);
      }

      const focus = hover.current ?? selected;
      const touches = (e: TopologyEdge) => focus != null && (e.source === focus || e.target === focus);

      // Synapses.
      for (const e of edges) {
        const a = pos[e.source];
        const b = pos[e.target];
        if (!a || !b) continue;
        const debate = e.kind === "debate";
        const c = curve(a, b, debate ? 26 : 10);
        const hot = debate && now < debateUntil.current;
        ctx.beginPath();
        ctx.moveTo(c[0].x, c[0].y);
        ctx.quadraticCurveTo(c[1].x, c[1].y, c[2].x, c[2].y);
        const grad = ctx.createLinearGradient(a.x, a.y, b.x, b.y);
        const from = KIND_RGB[nodes.find((n) => n.id === e.source)?.kind ?? "deterministic"] ?? KIND_RGB.deterministic;
        const to = KIND_RGB[nodes.find((n) => n.id === e.target)?.kind ?? "deterministic"] ?? KIND_RGB.deterministic;
        const base = touches(e) ? 0.55 : hot ? 0.5 + 0.3 * Math.sin(t * 30) : live ? 0.2 : 0.11;
        grad.addColorStop(0, rgba(from, base));
        grad.addColorStop(1, rgba(to, base));
        ctx.strokeStyle = grad;
        ctx.lineWidth = touches(e) ? 1.6 : 1;
        ctx.setLineDash(debate ? [4, 4] : []);
        ctx.stroke();
      }
      ctx.setLineDash([]);

      // Ambient drift, only with no live run, dim and slate-coloured.
      if (!live && !reduced && now - lastAmbient > 220 && edges.length) {
        lastAmbient = now;
        const flow = edges.filter((e) => e.kind !== "debate");
        const e = flow[Math.floor(Math.random() * flow.length)];
        if (e) sparks.current.push({ from: e.source, to: e.target, born: now, life: 2600, rgb: AMBIENT, size: 1.6, alpha: 0.45, offset: 0 });
      }

      // Sparks, drawn additively so they glow.
      ctx.globalCompositeOperation = "lighter";
      sparks.current = sparks.current.filter((s) => now < s.born + s.life);
      for (const s of sparks.current) {
        if (now < s.born) continue;
        const a = pos[s.from];
        const b = pos[s.to];
        if (!a || !b) continue;
        const edge = edges.find((e) => e.source === s.from && e.target === s.to);
        const c = curve(a, b, edge?.kind === "debate" ? 26 : 10);
        const k = (now - s.born) / s.life;
        for (let j = 0; j < 6; j++) {
          const tt = k - j * 0.025;
          if (tt < 0) break;
          const p = along(c, Math.min(tt, 1));
          const r = s.size * (1 - j * 0.13);
          const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 4);
          g.addColorStop(0, rgba(s.rgb, s.alpha * (1 - j * 0.15)));
          g.addColorStop(1, rgba(s.rgb, 0));
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(p.x, p.y, r * 4, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Neurons.
      for (const n of nodes) {
        const p = pos[n.id];
        if (!p) continue;
        const rgb = KIND_RGB[n.kind] ?? KIND_RGB.deterministic;
        const stat = nodeStats[n.id];
        const active =
          stat?.state === "ACTIVE" && Date.now() - Date.parse(stat.lastAt || "0") < ACTIVE_WINDOW_MS;
        const fire = fires.current[n.id];
        const sinceFire = fire ? now - fire.at : Infinity;
        const firing = sinceFire >= 0 && sinceFire < 1400;
        const phase = (n.id.length * 1.7) % (Math.PI * 2);
        const breathe = reduced ? 0 : Math.sin(t * 1.4 + phase) * 0.5 + 0.5;
        const isFocus = focus === n.id;
        const R = props.current.scene ? 10 : 8;

        const glowR = R * (active ? 4.2 + Math.sin(t * 6) * 0.6 : firing ? 5 - (sinceFire / 1400) * 2.5 : 2.4 + breathe * 0.5);
        const glowA = active ? 0.55 : firing ? 0.7 * (1 - sinceFire / 1400) + 0.2 : live ? 0.25 : 0.16 + breathe * 0.06;
        const glowRgb = firing && fire ? fire.rgb : rgb;
        const halo = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, glowR);
        halo.addColorStop(0, rgba(glowRgb, glowA));
        halo.addColorStop(1, rgba(glowRgb, 0));
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(p.x, p.y, glowR, 0, Math.PI * 2);
        ctx.fill();

        if (firing && fire) {
          const k = sinceFire / 1400;
          ctx.strokeStyle = rgba(fire.rgb, 0.8 * (1 - k));
          ctx.lineWidth = 2 * (1 - k) + 0.5;
          ctx.beginPath();
          ctx.arc(p.x, p.y, R + k * 34, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.globalCompositeOperation = "source-over";
        ctx.fillStyle = "#0B1220";
        ctx.beginPath();
        ctx.arc(p.x, p.y, R, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = rgba(rgb, active || firing || isFocus ? 1 : 0.75);
        ctx.lineWidth = isFocus ? 2.2 : 1.5;
        ctx.stroke();
        const core = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, R * 0.8);
        core.addColorStop(0, rgba(firing && fire ? fire.rgb : rgb, active || firing ? 1 : 0.55 + breathe * 0.2));
        core.addColorStop(1, rgba(rgb, 0));
        ctx.fillStyle = core;
        ctx.beginPath();
        ctx.arc(p.x, p.y, R * 0.8, 0, Math.PI * 2);
        ctx.fill();

        if (active) {
          ctx.strokeStyle = rgba(rgb, 0.9);
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.arc(p.x, p.y, R + 5, t * 5, t * 5 + Math.PI * 0.9);
          ctx.stroke();
        }
        if (selected === n.id) {
          ctx.strokeStyle = rgba(AMBER, 0.9);
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.arc(p.x, p.y, R + 9, 0, Math.PI * 2);
          ctx.stroke();
        }

        const label = n.label.length > 22 ? `${n.label.slice(0, 21)}…` : n.label;
        ctx.font = `${props.current.scene ? 10 : 9}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        ctx.fillStyle = isFocus || active || firing ? "#E2E8F0" : "rgba(148,163,184,0.75)";
        ctx.fillText(label.toUpperCase(), p.x, p.y + R + 6);

        // Risk ring: one dot per guardrail check that reported, green or red.
        if (n.id === "risk_guardrail" && props.current.scene) {
          const checks = Object.values(riskDots.current);
          checks.forEach((c, i) => {
            const a = -Math.PI / 2 + (i / Math.max(checks.length, 1)) * Math.PI * 2;
            const fresh = now - c.at < 2000;
            ctx.fillStyle = rgba(c.ok ? EMERALD : CRIMSON, fresh ? 1 : 0.7);
            ctx.beginPath();
            ctx.arc(p.x + Math.cos(a) * (R + 14), p.y + Math.sin(a) * (R + 14), fresh ? 3.2 : 2.4, 0, Math.PI * 2);
            ctx.fill();
          });
        }
        ctx.globalCompositeOperation = "lighter";
      }
      ctx.globalCompositeOperation = "source-over";

      // Captions: the latest thing each agent said, beside its neuron, fading out.
      captions.current = captions.current.filter((c) => now - c.born < CAPTION_MS);
      ctx.font = "11px ui-sans-serif, system-ui, sans-serif";
      ctx.textBaseline = "middle";
      captions.current.forEach((c, i) => {
        const p = pos[c.node];
        if (!p) return;
        const age = (now - c.born) / CAPTION_MS;
        const alpha = age < 0.1 ? age / 0.1 : 1 - Math.max(0, (age - 0.7) / 0.3);
        const width = Math.min(ctx.measureText(c.text).width, W * 0.32);
        const left = Math.min(Math.max(p.x + 16, 8), W - width - 20);
        const top = Math.max(14, Math.min(H - 20, p.y - 26 - (i % 2) * 18 - age * 10));
        ctx.fillStyle = `rgba(8,12,20,${0.78 * alpha})`;
        ctx.beginPath();
        ctx.roundRect(left - 8, top - 10, width + 16, 20, 10);
        ctx.fill();
        ctx.strokeStyle = rgba(c.rgb, 0.55 * alpha);
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = `rgba(226,232,240,${alpha})`;
        ctx.textAlign = "left";
        let text = c.text;
        while (ctx.measureText(text).width > width && text.length > 4) text = `${text.slice(0, -2)}…`;
        ctx.fillText(text, left, top);
      });

      // Status badge: LIVE only while a real run is sending events.
      const badge = live ? `● LIVE${liveTicker.current ? ` · ${liveTicker.current}` : ""}` : "○ IDLE · ambient motion only";
      ctx.font = "10px ui-monospace, SFMono-Regular, Menlo, monospace";
      ctx.textAlign = "right";
      ctx.textBaseline = "top";
      ctx.fillStyle = live ? rgba(CRIMSON, 0.65 + 0.35 * Math.sin(t * 5)) : "rgba(100,116,139,0.9)";
      ctx.fillText(badge, W - 10, 8);

      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [size.width, size.height]);

  const hit = (clientX: number, clientY: number): string | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    let best: string | null = null;
    let bestD = 18;
    for (const [id, p] of Object.entries(positions.current)) {
      const d = Math.hypot(p.x - x, p.y - y);
      if (d < bestD) {
        best = id;
        bestD = d;
      }
    }
    return best;
  };

  return (
    <div ref={wrapRef} className="relative h-full w-full">
      <canvas
        ref={canvasRef}
        style={{ width: size.width, height: size.height, display: "block" }}
        onMouseMove={(e) => {
          const id = hit(e.clientX, e.clientY);
          hover.current = id;
          e.currentTarget.style.cursor = id ? "pointer" : "default";
        }}
        onMouseLeave={() => {
          hover.current = null;
        }}
        onClick={(e) => {
          const id = hit(e.clientX, e.clientY);
          if (id) props.current.onSelect(id);
        }}
      />
    </div>
  );
}
