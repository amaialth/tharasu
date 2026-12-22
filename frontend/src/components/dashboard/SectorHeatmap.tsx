"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getSectorRotation } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Change } from "@/components/kit/Change";
import { Panel, PanelNote, SkeletonRows } from "@/components/kit/Panel";
import { Segmented } from "@/components/kit/Segmented";

/** GET /api/strategies/cyclical/sector-rotation (backend/cyclical.py analyze_sector_rotation). */
interface Sector {
  sector: string;
  avg_return_pct: number;
  top_stocks: string[];
}

const ROW = 34;

/** Sectors ranked by return. Changing the period re-ranks them, and each row travels to its new place. */
export function SectorHeatmap() {
  const [sectors, setSectors] = useState<Sector[]>([]);
  const [loading, setLoading] = useState(true);
  const [months, setMonths] = useState(3);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getSectorRotation(months)
      .then((d) => { if (live) setSectors((d as { sectors?: Sector[] }).sectors ?? []); })
      .catch(() => { if (live) setSectors([]); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [months]);

  const ranked = [...sectors].sort((a, b) => b.avg_return_pct - a.avg_return_pct);
  const rank = new Map(ranked.map((s, i) => [s.sector, i]));
  // Kept in name order in the page, so a new ranking only moves rows.
  const rows = [...sectors].sort((a, b) => a.sector.localeCompare(b.sector));
  const top = Math.max(0, ...sectors.map((s) => s.avg_return_pct));
  const bottom = Math.min(0, ...sectors.map((s) => s.avg_return_pct));
  const span = top - bottom || 1;
  const zero = (-bottom / span) * 100;
  const chosen = sectors.find((s) => s.sector === open) ?? ranked[0];

  return (
    <Panel
      title="Sectors"
      aside={
        <Segmented
          label="Period"
          value={months}
          onChange={(m) => { setMonths(m); setLoading(true); }}
          options={[{ value: 1, label: "1M" }, { value: 3, label: "3M" }, { value: 6, label: "6M" }]}
        />
      }
    >
      {loading && sectors.length === 0 ? <SkeletonRows rows={6} /> : sectors.length === 0 ? (
        <PanelNote>Sector returns could not be loaded. Choose a period to try again.</PanelNote>
      ) : (
        <>
          <ul className={cn("relative mx-2 mb-2 transition-opacity", loading && "opacity-50")} style={{ height: rows.length * ROW }} aria-busy={loading}>
            {rows.map((s) => {
              const up = s.avg_return_pct >= 0;
              const i = rank.get(s.sector) ?? 0;
              return (
                <li key={s.sector} className="absolute inset-x-0 transition-[translate] duration-700 ease-out-expo" style={{ translate: `0 ${i * ROW}px` }}>
                  <button
                    type="button"
                    aria-pressed={chosen?.sector === s.sector}
                    onClick={() => setOpen(s.sector)}
                    onPointerEnter={() => setOpen(s.sector)}
                    className={cn("grid h-8 w-full grid-cols-[4.5rem_1fr_4.5rem] items-center gap-3 rounded-md px-2 text-left transition-colors", chosen?.sector === s.sector && "bg-muted")}
                  >
                    <span className="truncate">{s.sector}</span>
                    <span className="relative h-3">
                      <span className="absolute -inset-y-2.5 w-px bg-border" style={{ left: `${zero}%` }} />
                      <span
                        className={cn("absolute inset-y-0 transition-[width] duration-700 ease-out-expo starting:w-0!", up ? "rounded-r-sm bg-gain" : "rounded-l-sm bg-loss")}
                        style={{ width: `${(Math.abs(s.avg_return_pct) / span) * 100}%`, ...(up ? { left: `${zero}%` } : { right: `${100 - zero}%` }) }}
                      />
                    </span>
                    <Change className="text-right" value={s.avg_return_pct} digits={1} />
                  </button>
                </li>
              );
            })}
          </ul>
          {chosen && (
            <PanelNote className="flex min-h-11 flex-wrap gap-x-3 gap-y-1">
              <span>Analyze in {chosen.sector}</span>
              {chosen.top_stocks.map((t) => <Link key={t} href={`/analysis?ticker=${encodeURIComponent(t)}`} className="font-medium text-primary hover:underline">{t}</Link>)}
            </PanelNote>
          )}
        </>
      )}
    </Panel>
  );
}
