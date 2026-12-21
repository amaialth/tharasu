"use client";

import { useEffect, useState } from "react";
import { getConcentrationSummary } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Panel, PanelNote, SkeletonRows } from "@/components/kit/Panel";

// One open position (backend/concentration.py get_open_positions; position_value
// is filled in by get_sector_allocation).
type OpenPosition = {
  id: string;
  ticker: string;
  sector: string;
  direction: string;
  entry_price: number | null;
  entry_date: string | null;
  source: "paper_trade" | "real_trade" | "local_position";
  position_value: number;
  strategy?: string | null;
  signal?: string | null;
  exchange?: string;
};

type SectorExposure = {
  count: number;
  percent: number;
  value: number;
  positions: OpenPosition[];
};

// GET /api/concentration/summary (backend/concentration.py get_concentration_summary).
type ConcentrationSummary = {
  risk_level: "HIGH" | "MEDIUM" | "LOW" | "NONE";
  risk_reason: string;
  total_positions: number;
  total_allocated_pct: number;
  top_sector: { name: string; count: number; percent: number } | null;
  by_sector: Record<string, SectorExposure>;
  concentrated_sectors: string[];
  limits: { max_positions_per_sector: number; max_percent_per_sector: number };
};

const SHOWN = 5;

/** Open positions per sector, drawn as slots so a sector over its limit is visible at a glance. */
export function ConcentrationWidget() {
  const [summary, setSummary] = useState<ConcentrationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [all, setAll] = useState(false);

  useEffect(() => {
    getConcentrationSummary()
      .then((data) => setSummary(data as ConcentrationSummary))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <Panel title="Open positions by sector"><SkeletonRows rows={4} /></Panel>;
  if (!summary || summary.total_positions === 0) return null;

  const limit = summary.limits.max_positions_per_sector;
  const share = summary.limits.max_percent_per_sector;
  const over = summary.concentrated_sectors ?? [];
  const sectors = Object.entries(summary.by_sector ?? {})
    .map(([name, d]) => ({ name, ...d, over: over.includes(name) }))
    .sort((a, b) => Number(b.over) - Number(a.over) || b.percent - a.percent);

  return (
    <Panel title="Open positions by sector" aside={`${summary.total_positions} open`}>
      <div className="divide-y border-t">
        {(all ? sectors : sectors.slice(0, SHOWN)).map((s, i) => (
          <details key={s.name} className="row-in" style={{ "--i": i } as React.CSSProperties}>
            <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,1fr)_auto_3.5rem] items-center gap-3 px-4 py-2 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
              <span className="truncate">{s.name}</span>
              <span className="flex gap-0.5" role="img" aria-label={`${s.count} positions, limit ${limit}`}>
                {Array.from({ length: Math.max(limit, s.count) }, (_, n) => (
                  <span key={n} className={cn("h-4 w-2 rounded-[2px]", n >= limit ? "bg-caution" : n < s.count ? "bg-primary" : "bg-border")} />
                ))}
              </span>
              <span className={cn("text-right text-sm", s.percent > share ? "font-semibold text-caution" : "text-muted-foreground")}>{s.percent}%</span>
            </summary>
            <p className="unfold px-4 pb-3 text-sm text-muted-foreground">{s.positions.map((p) => p.ticker).join(", ")}</p>
          </details>
        ))}
      </div>
      <PanelNote>
        {over.length > 0
          ? <span className="font-medium text-caution">{over.length} sector{over.length === 1 ? " is" : "s are"} over the limit of {limit} positions or {share}% of capital. </span>
          : `Limit: ${limit} positions or ${share}% of capital per sector. `}
        {sectors.length > SHOWN && (
          <Button variant="link" className="h-auto p-0" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${sectors.length}`}</Button>
        )}
      </PanelNote>
    </Panel>
  );
}
