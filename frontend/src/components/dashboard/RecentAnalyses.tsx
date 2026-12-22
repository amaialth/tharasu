"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getAnalysisHistory } from "@/lib/api";
import type { AnalysisHistoryItem } from "@/lib/types";
import { Panel, PanelNote } from "@/components/kit/Panel";

const tone = (signal: string) =>
  /BUY|OVERWEIGHT/.test(signal) ? "text-gain" : /SELL|SHORT|UNDERWEIGHT/.test(signal) ? "text-loss" : "text-muted-foreground";

export function RecentAnalyses() {
  const [analyses, setAnalyses] = useState<AnalysisHistoryItem[]>([]);

  useEffect(() => {
    getAnalysisHistory(5).then((data) => setAnalyses(data as AnalysisHistoryItem[])).catch(() => {});
  }, []);

  return (
    <Panel title="Recent analyses" aside={<Link href="/portfolio?tab=trades" className="font-medium text-primary hover:underline">All</Link>}>
      {analyses.length === 0 ? (
        <PanelNote>No analyses yet. <Link href="/analyze" className="font-medium text-primary hover:underline">Run your first one</Link>.</PanelNote>
      ) : (
        <ul className="divide-y border-t">
          {analyses.map((a, i) => (
            <li key={a.task_id} className="row-in" style={{ "--i": i } as React.CSSProperties}>
              <Link href={`/analysis/${a.task_id}`} className="flex items-baseline gap-3 px-4 py-2 hover:bg-muted/60">
                <span className="font-semibold">{a.ticker}</span>
                <span className="text-sm text-muted-foreground">{a.trade_date}</span>
                <span className={`ml-auto font-semibold ${tone(a.signal || "")}`}>{a.signal}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
