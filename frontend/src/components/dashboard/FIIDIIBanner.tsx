"use client";

import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { getFiiDiiBias, getFiiDiiToday } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Change } from "@/components/kit/Change";
import { Panel, PanelBody, PanelNote, SkeletonRows } from "@/components/kit/Panel";
import { Segmented } from "@/components/kit/Segmented";

// GET /api/fii-dii/bias (backend/fii_dii.py get_market_bias). With no FII/DII
// history it returns only the first shape, with null nets.
type FiiDiiBias =
  | {
      bias: "NEUTRAL";
      confidence: "NONE";
      score_adjustment: number;
      reasoning: string;
      today_fii_net: null;
      today_dii_net: null;
    }
  | {
      bias: "BULLISH" | "BEARISH" | "MIXED" | "NEUTRAL";
      confidence: "HIGH" | "MEDIUM" | "LOW";
      score_adjustment: number;
      reasoning: string;
      today_fii_net: number;
      today_dii_net: number;
      fii_5d_net: number;
      dii_5d_net: number;
      data_date: string;
    };

/** What foreign (FII) and domestic (DII) funds bought or sold, pulling left or right of zero. */
export function FIIDIIBanner() {
  const [bias, setBias] = useState<FiiDiiBias | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [period, setPeriod] = useState<"day" | "week">("day");

  // The panel only shows the bias. /today is still requested because it
  // fetches and caches today's NSE figures into the history /bias reads.
  const fetchData = () =>
    Promise.all([
      getFiiDiiBias().catch(() => null) as Promise<FiiDiiBias | null>,
      getFiiDiiToday().catch(() => null),
    ])
      .then(([biasRes]) => setBias(biasRes))
      .finally(() => setLoading(false));

  const refresh = async () => {
    setRefreshing(true);
    try {
      await getFiiDiiToday(true);
      await fetchData();
    } catch {}
    setRefreshing(false);
  };

  useEffect(() => {
    fetchData();
  }, []);

  const again = (
    <Button size="icon-sm" variant="ghost" onClick={refresh} disabled={refreshing} aria-label="Refresh fund flows from NSE" title="Refresh from NSE">
      <RefreshCw className={cn(refreshing && "animate-spin")} />
    </Button>
  );

  if (loading) return <Panel title="Fund flows"><SkeletonRows rows={2} /></Panel>;
  if (!bias || bias.today_fii_net == null) {
    return <Panel title="Fund flows" aside={again}><PanelNote>No figures yet. NSE may be blocking requests right now, so try again in a few minutes.</PanelNote></Panel>;
  }

  const rows = period === "day"
    ? [{ name: "FII", net: bias.today_fii_net }, { name: "DII", net: bias.today_dii_net }]
    : [{ name: "FII", net: bias.fii_5d_net }, { name: "DII", net: bias.dii_5d_net }];
  const most = Math.max(...rows.map((r) => Math.abs(r.net)), 1);

  return (
    <Panel title="Fund flows" aside={<><Segmented label="Period" value={period} onChange={setPeriod} options={[{ value: "day", label: "Day" }, { value: "week", label: "5 days" }]} />{again}</>}>
      <PanelBody className="space-y-2.5">
        {rows.map((r) => (
          <div key={r.name} className="grid grid-cols-[2rem_1fr_5rem] items-center gap-3">
            <span className="font-medium">{r.name}</span>
            <span className="relative h-4">
              <span className="absolute -inset-y-1 left-1/2 w-px bg-border" />
              {/* One bar, scaled either side of zero, so it swings through the middle when the sign changes. */}
              <span
                className={cn("absolute inset-y-0 left-1/2 w-1/2 origin-left transition-[scale,background-color] duration-700 ease-out-expo starting:scale-x-0!", r.net >= 0 ? "bg-gain" : "bg-loss")}
                style={{ scale: `${r.net / most} 1` }}
              />
            </span>
            <Change className="text-right font-semibold" value={r.net} digits={0} suffix="" />
          </div>
        ))}
        <p className="text-sm text-muted-foreground">Rupees crore, to {bias.data_date}</p>
      </PanelBody>
      <PanelNote>
        {bias.reasoning}. {bias.score_adjustment === 0 ? "Pick scores are unchanged." : `Every pick score is ${bias.score_adjustment > 0 ? "raised" : "lowered"} by ${Math.abs(bias.score_adjustment)}.`}
      </PanelNote>
    </Panel>
  );
}
