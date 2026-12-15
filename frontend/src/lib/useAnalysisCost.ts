"use client";

import { useEffect, useState } from "react";
import { getRecentAnalysisCost } from "@/lib/api";

// What your recent AI analyses actually cost, measured by the backend's
// StatsCallback. Screens used to quote three different figures (Rs.15-25,
// ~Rs.32 and a Haiku + Sonnet table that was no longer the default).
export type AnalysisCost = { n: number; median_inr: number | null; low_inr: number | null; high_inr: number | null };

export function useAnalysisCost(): AnalysisCost | null {
  const [cost, setCost] = useState<AnalysisCost | null>(null);
  useEffect(() => {
    let alive = true;
    getRecentAnalysisCost()
      .then((c) => {
        if (alive) setCost(c as AnalysisCost);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);
  return cost;
}

/** "~Rs.31 each (your last 8 runs)", or null before any run has been measured. */
export function costLabel(cost: AnalysisCost | null): string | null {
  if (!cost || !cost.n || cost.median_inr == null) return null;
  return `~Rs.${cost.median_inr} each (your last ${cost.n} run${cost.n === 1 ? "" : "s"})`;
}
