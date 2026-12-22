"use client";

/** Pane chrome: the numbered monospace header every panel in the grid uses. */

import type { ReactNode } from "react";

export function Pane({
  index,
  title,
  right,
  children,
  className = "",
  bodyClassName = "",
}: {
  index: string;
  title: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section
      className={`flex min-h-0 flex-col overflow-hidden rounded-sm border border-[#1E293B] bg-[#0C111C] ${className}`}
    >
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-[#1E293B] px-3 py-1.5">
        <h2 className="truncate font-mono text-[11px] uppercase tracking-[0.16em] text-[#64748B]">
          <span className="text-[#38BDF8]">[ {index} {"//"}</span>{" "}
          <span className="text-[#CBD5E1]">{title}</span>{" "}
          <span className="text-[#38BDF8]">]</span>
        </h2>
        {right ? <div className="shrink-0">{right}</div> : null}
      </header>
      <div className={`min-h-0 flex-1 ${bodyClassName}`}>{children}</div>
    </section>
  );
}

export function Tag({
  children,
  tone = "slate",
}: {
  children: ReactNode;
  tone?: "slate" | "cyan" | "violet" | "amber" | "emerald" | "crimson";
}) {
  const tones: Record<string, string> = {
    slate: "border-[#334155] text-[#94A3B8]",
    cyan: "border-[#38BDF8]/40 text-[#38BDF8]",
    violet: "border-[#A855F7]/40 text-[#C084FC]",
    amber: "border-[#F59E0B]/40 text-[#F59E0B]",
    emerald: "border-[#10B981]/40 text-[#10B981]",
    crimson: "border-[#F43F5E]/40 text-[#F43F5E]",
  };
  return (
    <span
      className={`rounded-sm border px-1.5 py-0.5 font-mono text-[11px] uppercase tracking-wider ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-full items-center justify-center px-4 text-center font-mono text-[11px] leading-relaxed text-[#475569]">
      {children}
    </div>
  );
}
