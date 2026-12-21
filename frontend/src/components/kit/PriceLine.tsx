"use client";

import { useId, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";

export type PricePoint = { time: string; close: number };
type Level = { value: number; label: string };

const W = 1000;
const NO_LEVELS: Level[] = [];
const day = (d: string) => new Date(`${d.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
const money = (v: number) => v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Closing prices as a line that draws itself, then follows the pointer or the arrow keys. */
export function PriceLine({ points, levels = NO_LEVELS, label, height = 130, className }: { points: PricePoint[]; levels?: Level[]; label: string; height?: number; className?: string }) {
  const [at, setAt] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const fill = useId();

  const { path, area, x, y } = useMemo(() => {
    const values = [...points.map((p) => p.close), ...levels.map((l) => l.value)];
    const lo = Math.min(...values);
    const hi = Math.max(...values);
    const pad = (hi - lo) * 0.08 || 1;
    const x = (i: number) => (points.length > 1 ? (i / (points.length - 1)) * W : W / 2);
    const y = (v: number) => (1 - (v - lo + pad) / (hi - lo + pad * 2)) * height;
    const path = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(p.close).toFixed(1)}`).join("");
    return { path, area: `${path}L${W} ${height}L0 ${height}Z`, x, y };
  }, [points, levels, height]);

  if (points.length < 2) return null;
  const last = points.length - 1;
  const shown = at ?? last;
  const p = points[shown];
  const move = ((p.close - points[0].close) / points[0].close) * 100;

  const follow = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (r) setAt(Math.round(Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * last));
  };

  return (
    <div className={className}>
      <div className="mb-1 flex flex-wrap items-baseline gap-x-3 text-sm">
        <span className="opacity-80">{label}</span>
        <strong className="font-semibold">{money(p.close)}</strong>
        <span className="opacity-80">{day(p.time)}, {move >= 0 ? "+" : "\u2212"}{Math.abs(move).toFixed(1)}% since {day(points[0].time)}</span>
      </div>
      <div
        ref={box}
        role="slider"
        tabIndex={0}
        aria-label={`${label}, closing price by day`}
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={shown}
        aria-valuetext={`${day(p.time)}: ${money(p.close)}`}
        className="relative cursor-crosshair touch-pan-y rounded-sm"
        style={{ height }}
        onPointerMove={(e) => follow(e.clientX)}
        onPointerDown={(e) => follow(e.clientX)}
        onPointerLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
        onKeyDown={(e) => {
          const step = { ArrowLeft: -1, ArrowRight: 1, Home: -last, End: last }[e.key];
          if (step === undefined) return;
          e.preventDefault();
          setAt(Math.min(last, Math.max(0, shown + step)));
        }}
      >
        <svg viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible" aria-hidden>
          <defs>
            <linearGradient id={fill} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="currentColor" stopOpacity="0.22" />
              <stop offset="1" stopColor="currentColor" stopOpacity="0" />
            </linearGradient>
          </defs>
          <g className="wipe-in" key={points[0].time + points.length}>
            <path d={area} fill={`url(#${fill})`} />
            <path d={path} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
          </g>
          {levels.map((l) => (
            <line key={l.label} x1="0" x2={W} y1={y(l.value)} y2={y(l.value)} stroke="currentColor" strokeOpacity="0.45" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
          ))}
        </svg>
        {levels.map((l) => (
          <span key={l.label} className={cn("pointer-events-none absolute left-0 text-xs opacity-80", y(l.value) < 20 ? "translate-y-0.5" : "-translate-y-full")} style={{ top: y(l.value) }}>
            {l.label} {l.value.toLocaleString("en-IN", { maximumFractionDigits: 0 })}
          </span>
        ))}
        <span className={cn("pointer-events-none absolute inset-y-0 w-px bg-current transition-opacity", at == null ? "opacity-0" : "opacity-50")} style={{ left: `${(x(shown) / W) * 100}%` }} />
        <span className="pointer-events-none absolute size-2.5 -translate-1/2 rounded-full bg-current" style={{ left: `${(x(shown) / W) * 100}%`, top: y(p.close) }} />
      </div>
    </div>
  );
}
