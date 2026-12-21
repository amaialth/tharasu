"use client";

import { useEffect, useState } from "react";
import { useIsMounted } from "@/lib/useIsMounted";
import { getCalendarToday, getCalendarUpcoming } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Panel, PanelNote } from "@/components/kit/Panel";

type EventImpact = "VERY_HIGH" | "HIGH" | "MEDIUM" | "LOW";

// One market-wide event (backend/calendar_data.py get_market_events_in_range).
type MarketEvent = {
  date: string;
  type: "RBI_POLICY" | "BUDGET" | "FOMC" | "FNO_EXPIRY";
  name: string;
  impact: EventImpact;
  category: string;
  description: string;
};

// One earnings_calendar row (backend/calendar_data.py get_earnings_in_range).
type EarningsEvent = {
  ticker: string;
  event_date: string;
  event_type: string;
  description: string | null;
  fetched_at: string | null;
};

// GET /api/calendar/today (backend/routers/calendar.py today_events).
type CalendarToday = {
  date: string;
  market_events: MarketEvent[];
  earnings: EarningsEvent[];
  total: number;
};

// GET /api/calendar/upcoming (backend/calendar_data.py get_upcoming_events).
type CalendarUpcoming = {
  from_date: string;
  to_date: string;
  market_events: MarketEvent[];
  earnings: EarningsEvent[];
  total: number;
};

// A market event or an earnings row (relabelled below) as one list item.
// Market events carry `date`, earnings rows carry `event_date` and `ticker`.
type CalendarRow = {
  type: string;
  name: string | null;
  impact?: string;
  description?: string | null;
  date?: string;
  event_date?: string;
  ticker?: string;
};

// today is passed in rather than read here: a function that calls new Date()
// while rendering gives the server and the browser different answers.
function formatDateRelative(dateStr: string, now: Date): string {
  try {
    const today = new Date(now);
    today.setHours(0, 0, 0, 0);
    const target = new Date(dateStr);
    target.setHours(0, 0, 0, 0);
    const diffDays = Math.round((target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
    if (diffDays === 0) return "Today";
    if (diffDays === 1) return "Tomorrow";
    if (diffDays <= 7) return `In ${diffDays} days`;
    return target.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  } catch {
    return dateStr;
  }
}

const HIGH = ["HIGH", "VERY_HIGH"];

/** Events that move prices, today first. Each row opens to say what to expect. */
export function CalendarBanner() {
  const [today, setToday] = useState<CalendarToday | null>(null);
  // The "In N days" labels read the clock, so they render only once mounted;
  // the server has no visitor clock to agree with.
  const mounted = useIsMounted();
  const [upcoming, setUpcoming] = useState<CalendarUpcoming | null>(null);

  useEffect(() => {
    Promise.all([
      getCalendarToday() as Promise<CalendarToday>,
      getCalendarUpcoming(14) as Promise<CalendarUpcoming>,
    ])
      .then(([t, u]) => {
        setToday(t);
        setUpcoming(u);
      })
      .catch(() => {});
  }, []);

  const row = (e: EarningsEvent): CalendarRow => ({ ...e, type: "earnings", name: e.description ?? `${e.ticker} earnings` });
  const now: CalendarRow[] = [...(today?.market_events ?? []), ...(today?.earnings ?? []).map(row)];
  const coming: CalendarRow[] = [...(upcoming?.market_events ?? []), ...(upcoming?.earnings ?? []).map(row)];
  const next = coming
    .filter((e) => (e.date || e.event_date) !== today?.date)
    .sort((a, b) => (a.date || a.event_date || "").localeCompare(b.date || b.event_date || ""));
  const events = [...now, ...next].slice(0, 10);
  if (events.length === 0) return null;

  return (
    <Panel title="Next 14 days">
      <div className="divide-y border-t">
        {events.map((e, i) => {
          const date = e.date || e.event_date || "";
          const loud = HIGH.includes(e.impact ?? "");
          return (
            <details key={`${e.name}-${date}-${i}`} className="group">
              <summary className="flex cursor-pointer list-none items-baseline justify-between gap-3 px-4 py-2 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
                <span className={cn("min-w-0", loud && "font-semibold text-caution")}>{e.name}{e.ticker && ` (${e.ticker})`}</span>
                <span className="shrink-0 text-sm text-muted-foreground">{mounted ? formatDateRelative(date, new Date()) : date}</span>
              </summary>
              {e.description && <p className="unfold px-4 pb-3 text-sm text-muted-foreground">{e.description}</p>}
            </details>
          );
        })}
      </div>
      <PanelNote>Stocks with an event close by get a lower pick score.</PanelNote>
    </Panel>
  );
}
