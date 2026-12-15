"use client";

import { useIsMounted } from "@/lib/useIsMounted";
import { istClock } from "@/lib/ist";

import { MarketOverview } from "@/components/dashboard/MarketOverview";
import { Watchlist } from "@/components/dashboard/Watchlist";
import { RecentAnalyses } from "@/components/dashboard/RecentAnalyses";
import { TodayPicks } from "@/components/dashboard/TodayPicks";
import { WorkflowGuide } from "@/components/dashboard/WorkflowGuide";
import { QuickActions } from "@/components/dashboard/QuickActions";
import { SectorHeatmap } from "@/components/dashboard/SectorHeatmap";
import { FIIDIIBanner } from "@/components/dashboard/FIIDIIBanner";
import { CalendarBanner } from "@/components/dashboard/CalendarBanner";
import { ConcentrationWidget } from "@/components/dashboard/ConcentrationWidget";
import { DailyVerdict } from "@/components/dashboard/DailyVerdict";
import { RegimeBadge } from "@/components/dashboard/RegimeBadge";

// Both helpers take the clock as an argument rather than reading it: a
// component that calls new Date() during render produces different HTML on the
// server and in the browser, which React reports as a hydration mismatch.
function getGreeting(now: Date) {
  const hour = now.getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

// The greeting follows the visitor's own clock; the market line follows NSE's.
// It used to read the local clock too, so from New York at 11:37 PM it said
// "Market closed" during the Mumbai morning session.
function getDayContext(now: Date) {
  const { hour, minute, weekday } = istClock(now);
  const totalMin = hour * 60 + minute;
  if (weekday === 0 || weekday === 6) return "Weekend: NSE is closed. Plan Monday's trades based on the top picks.";
  // IST: pre-market 9:00-9:15, open 9:15-15:30, post 15:30-16:00
  if (totalMin < 9 * 60) return "Market opens at 9:15 AM. Good time to plan your trades.";
  if (totalMin < 9 * 60 + 15) return "Market opens in minutes. Review overnight news and top picks.";
  if (totalMin < 10 * 60 + 30) return "Opening hour — watch for gaps and early breakouts.";
  if (totalMin < 14 * 60) return "Mid-session — most stable period. Good for swing trade entries.";
  if (totalMin < 15 * 60 + 30) return "Closing hour — last chance for intraday trades, plan swing setups.";
  if (totalMin < 16 * 60) return "Market closed. Review today's trades and prep for tomorrow.";
  return "Market closed. Plan tomorrow's trades based on today's top picks.";
}

export default function DashboardPage() {
  // False on the server and on the first client render, true afterwards: the
  // greeting and market-phase line depend on the visitor's clock, so they are
  // rendered only once mounted. Both renders then agree and the space is
  // reserved so nothing jumps.
  const mounted = useIsMounted();

  return (
    <div className="p-6 space-y-5 max-w-7xl">
      {/* Greeting */}
      <div className="min-h-[3.25rem]">
        {mounted && (
          <>
            <h1 className="text-2xl font-bold">{getGreeting(new Date())}</h1>
            <p className="text-sm text-muted-foreground mt-1">{getDayContext(new Date())}</p>
          </>
        )}
      </div>

      {/* Market Status Bar */}
      <MarketOverview />

      {/* Market Regime Badge — shows current regime (Bull/Bear/Sideways/High-Vol)
          so traders know which conditional signal weights to expect */}
      <RegimeBadge />

      {/* === HEADLINE DECISION CARD ===
          Synthesizes all filters into one TRADE / SELECTIVE / STAND DOWN verdict */}
      <DailyVerdict />

      {/* FII/DII Flow Banner */}
      <FIIDIIBanner />

      {/* Calendar / Events Banner */}
      <CalendarBanner />

      {/* Sector Concentration Widget — auto-hides if no open positions */}
      <ConcentrationWidget />

      {/* Today's Top Picks — auto-loaded */}
      <TodayPicks universe="nifty100" />

      {/* Sector Heatmap */}
      <SectorHeatmap />

      {/* Workflow Guide */}
      <WorkflowGuide />

      {/* Watchlist + Recent Analyses side by side */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Watchlist />
        <RecentAnalyses />
      </div>

      {/* Quick Actions */}
      <QuickActions />
    </div>
  );
}
