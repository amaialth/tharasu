"use client";

/** One instrument's session: price against its opening range, stop and target, with its paper trades marked. */

import { useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { formatIstTime } from "@/lib/ist";
import { price, rupees, type Point } from "@/components/command-center/terminal/types";

export type Mark = { t: number; p: number; kind: "entry" | "exit"; short: boolean; pnl?: number | null };
export type ChartLevel = { value: number; label: string; tone: "range" | "stop" | "target" };

const W = 1000;
const H = 300;
const LEVEL_TONE = { range: "text-primary", stop: "text-loss", target: "text-gain" };

export function FocusChart({ points, levels, marks, session }: { points: Point[]; levels: ChartLevel[]; marks: Mark[]; session: [number, number] | null }) {
  const box = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<number | null>(null);
  if (points.length < 2) return null;

  const [t0, t1] = session ?? [points[0].t, points[points.length - 1].t];
  // A stop or target far from the day's prices would flatten the line, so levels beyond 1.5 times the day's span are listed, not drawn.
  const ps = points.map((p) => p.p);
  const lo0 = Math.min(...ps);
  const hi0 = Math.max(...ps);
  const span = hi0 - lo0 || hi0 * 0.002;
  const near = levels.filter((l) => l.value >= lo0 - span * 1.5 && l.value <= hi0 + span * 1.5);
  const shownMarks = marks.filter((m) => m.t >= t0 && m.t <= t1);
  const all = [...ps, ...near.map((l) => l.value), ...shownMarks.map((m) => m.p)];
  const lo = Math.min(...all) - span * 0.06;
  const hi = Math.max(...all) + span * 0.06;
  const x = (t: number) => ((t - t0) / (t1 - t0 || 1)) * W;
  const y = (v: number) => (1 - (v - lo) / (hi - lo)) * H;
  const pct = (v: number, of: number) => `${(v / of) * 100}%`;
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)} ${y(p.p).toFixed(1)}`).join("");
  const range = near.filter((l) => l.tone === "range").map((l) => y(l.value));
  const last = points.length - 1;
  const shown = points[at ?? last];
  const hours: number[] = [];
  for (let t = Math.ceil(t0 / 3_600_000) * 3_600_000 + 1_800_000; t < t1; t += 3_600_000) hours.push(t);

  const follow = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return;
    const t = t0 + ((clientX - r.left) / r.width) * (t1 - t0);
    let best = 0;
    points.forEach((p, i) => { if (Math.abs(p.t - t) < Math.abs(points[best].t - t)) best = i; });
    setAt(best);
  };

  // Labels that would overlap are pushed down in order.
  const tags = [...near].sort((a, b) => b.value - a.value).reduce<{ l: ChartLevel; top: number }[]>((out, l) => {
    const top = (y(l.value) / H) * 100;
    const prev = out[out.length - 1];
    return [...out, { l, top: prev ? Math.max(top, prev.top + 7) : top }];
  }, []);

  return (
    <div className="@container">
      <div className="grid grid-cols-[minmax(0,1fr)_6.5rem] gap-2">
        <div
          ref={box}
          role="slider"
          tabIndex={0}
          aria-label="Price through the session"
          aria-valuemin={0}
          aria-valuemax={last}
          aria-valuenow={at ?? last}
          aria-valuetext={`${formatIstTime(shown.t)}: ${price(shown.p)}`}
          className="relative h-64 cursor-crosshair touch-pan-y rounded-sm lg:h-80"
          onPointerMove={(e) => follow(e.clientX)}
          onPointerDown={(e) => follow(e.clientX)}
          onPointerLeave={() => setAt(null)}
          onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            const step = { ArrowLeft: -1, ArrowRight: 1, Home: -last, End: last }[e.key];
            if (step === undefined) return;
            e.preventDefault();
            setAt(Math.min(last, Math.max(0, (at ?? last) + step)));
          }}
        >
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 size-full" aria-hidden>
            {hours.map((t) => <line key={t} x1={x(t)} x2={x(t)} y1="0" y2={H} className="stroke-border" vectorEffect="non-scaling-stroke" />)}
            {range.length === 2 && <rect x="0" width={W} y={Math.min(...range)} height={Math.abs(range[0] - range[1])} className="fill-primary/8" />}
            {near.map((l) => (
              <line key={l.label} x1="0" x2={W} y1={y(l.value)} y2={y(l.value)} className={cn("stroke-current", LEVEL_TONE[l.tone])} strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />
            ))}
            <path d={line} fill="none" className="stroke-foreground" strokeWidth="1.75" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          </svg>
          {shownMarks.map((m, i) => (
            <span
              key={i}
              title={`${m.kind === "entry" ? (m.short ? "Sold short" : "Bought") : "Closed"} at ${price(m.p)}, ${formatIstTime(m.t)}${m.pnl != null ? `, ${rupees(m.pnl, true)}` : ""}`}
              className={cn(
                "absolute size-3.5 -translate-1/2 border-2 border-card",
                m.kind === "entry" ? "rotate-45 bg-primary" : "rounded-full",
                m.kind === "exit" && ((m.pnl ?? 0) >= 0 ? "bg-gain" : "bg-loss"),
              )}
              style={{ left: pct(x(m.t), W), top: pct(y(m.p), H) }}
            />
          ))}
          {at != null && <span className="pointer-events-none absolute inset-y-0 w-px bg-foreground/40" style={{ left: pct(x(shown.t), W) }} />}
          <span className="pointer-events-none absolute size-2 -translate-1/2 rounded-full bg-foreground" style={{ left: pct(x(shown.t), W), top: pct(y(shown.p), H) }} />
          {at != null && (
            <span
              className={cn("pointer-events-none absolute top-1 rounded bg-foreground px-1.5 py-0.5 text-xs whitespace-nowrap text-background", x(shown.t) > W * 0.7 ? "-translate-x-[calc(100%+6px)]" : "translate-x-1.5")}
              style={{ left: pct(x(shown.t), W) }}
            >
              {formatIstTime(shown.t)}, {price(shown.p)}
            </span>
          )}
        </div>
        <div className="relative text-xs font-stretch-[84%]">
          {tags.map(({ l, top }) => (
            <span key={l.label} className={cn("absolute left-0 -translate-y-1/2 leading-tight whitespace-nowrap", LEVEL_TONE[l.tone])} style={{ top: `${top}%` }}>
              {l.label} {price(l.value)}
            </span>
          ))}
        </div>
      </div>
      <div className="relative mr-28 h-5 text-xs text-muted-foreground" aria-hidden>
        {hours.map((t, i) => <span key={t} className={cn("absolute top-1 -translate-x-1/2 whitespace-nowrap", i % 2 === 1 && "hidden @xl:inline")} style={{ left: pct(x(t), W) }}>{formatIstTime(t)}</span>)}
      </div>
    </div>
  );
}
