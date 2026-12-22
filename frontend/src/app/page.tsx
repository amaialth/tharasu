"use client";

import { Calculator } from "lucide-react";
import { useIsMounted } from "@/lib/useIsMounted";
import { istClock } from "@/lib/ist";
import { useShell } from "@/lib/shell-store";
import { dailyWorkflowHelp } from "@/lib/help-content";
import { costLabel, useAnalysisCost } from "@/lib/useAnalysisCost";
import { Button } from "@/components/ui/button";
import { HelpSection } from "@/components/HelpSection";
import { CalendarBanner } from "@/components/dashboard/CalendarBanner";
import { ConcentrationWidget } from "@/components/dashboard/ConcentrationWidget";
import { FIIDIIBanner } from "@/components/dashboard/FIIDIIBanner";
import { RecentAnalyses } from "@/components/dashboard/RecentAnalyses";
import { RiskHero } from "@/components/dashboard/RiskHero";
import { SectorHeatmap } from "@/components/dashboard/SectorHeatmap";
import { TodayPicks } from "@/components/dashboard/TodayPicks";
import { Watchlist } from "@/components/dashboard/Watchlist";

// Takes the clock as an argument rather than reading it: a component that calls
// new Date() during render produces different HTML on the server and in the
// browser, which React reports as a hydration mismatch. The line follows NSE's
// clock, not the visitor's.
function getDayContext(now: Date) {
  const { hour, minute, weekday } = istClock(now);
  const totalMin = hour * 60 + minute;
  if (weekday === 0 || weekday === 6) return "Weekend. NSE is closed, so plan Monday's trades from the picks below.";
  // IST: pre-market 9:00-9:15, open 9:15-15:30, post 15:30-16:00
  if (totalMin < 9 * 60) return "Good time to plan your trades.";
  if (totalMin < 9 * 60 + 15) return "Market opens in minutes. Review overnight news and the picks.";
  if (totalMin < 10 * 60 + 30) return "Opening hour. Watch for gaps and early breakouts.";
  if (totalMin < 14 * 60) return "Mid-session, the most stable period. Good for swing trade entries.";
  if (totalMin < 15 * 60 + 30) return "Closing hour. Last chance for intraday trades; plan swing setups.";
  return "Market closed. Review today's trades and plan tomorrow's.";
}

export default function DashboardPage() {
  const mounted = useIsMounted();
  const setCalculatorOpen = useShell((s) => s.setCalculatorOpen);
  const cost = costLabel(useAnalysisCost());

  return (
    <div className="mx-auto max-w-[1600px] space-y-4 p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="text-3xl font-bold">Today</h1>
        <p className="min-h-6 text-muted-foreground">{mounted && getDayContext(new Date())}</p>
        <Button variant="outline" className="ml-auto" onClick={() => setCalculatorOpen(true)}>
          <Calculator /> Position size
        </Button>
      </div>

      <RiskHero />

      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-4">
          <TodayPicks universe="nifty100" />
          <SectorHeatmap />
          <div className="grid items-start gap-4 xl:grid-cols-2">
            <Watchlist />
            <RecentAnalyses />
          </div>
        </div>
        <div className="grid min-w-0 items-start gap-4 md:grid-cols-2 xl:grid-cols-1">
          <FIIDIIBanner />
          <ConcentrationWidget />
          <CalendarBanner />
        </div>
      </div>

      <HelpSection title="A daily routine" items={dailyWorkflowHelp(cost)} />
    </div>
  );
}
