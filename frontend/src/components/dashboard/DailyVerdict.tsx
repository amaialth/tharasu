"use client";

import { useEffect, useState } from "react";
import { getDailyVerdict } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { AlertTriangle, ChevronDown, ChevronUp, HelpCircle, Loader2, ShieldAlert, ShieldCheck, type LucideIcon } from "lucide-react";
import { statusColors } from "@/lib/status-colors";

// GET /api/daily-verdict/ (backend/daily_verdict.py compute_daily_verdict).
type DailyVerdictResponse = {
  date: string;
  verdict: "GREEN" | "YELLOW" | "RED" | "UNKNOWN";
  label: string;
  action: string;
  recommended_position_size_pct: number | null;
  expected_range_pct: number | null;
  reasons: string[];
  history: { days_pct: number; avg_range: number; big_move_pct: number; big_drop_pct: number } | null;
  data_until: string | null;
  thresholds: { yellow_above: number; red_from: number };
  notes: { topic: string; text: string }[];
};

const STYLES: Record<DailyVerdictResponse["verdict"], { bg: string; border: string; text: string; icon: LucideIcon; pill: string }> = {
  GREEN: { bg: "!bg-green-50 dark:!bg-green-950/50", border: "border-green-300 dark:border-green-800", text: "text-green-800 dark:text-green-300", icon: ShieldCheck, pill: "bg-green-600" },
  YELLOW: { bg: "!bg-yellow-50 dark:!bg-yellow-950/50", border: "border-yellow-300 dark:border-yellow-800", text: "text-yellow-900 dark:text-yellow-300", icon: AlertTriangle, pill: "bg-yellow-600" },
  RED: { bg: "!bg-red-50 dark:!bg-red-950/50", border: "border-red-300 dark:border-red-800", text: "text-red-900 dark:text-red-300", icon: ShieldAlert, pill: "bg-red-600" },
  UNKNOWN: { bg: "", border: "border-border", text: "text-foreground", icon: HelpCircle, pill: "bg-gray-500" },
};

const day = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

export function DailyVerdict() {
  const [v, setVerdict] = useState<DailyVerdictResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    getDailyVerdict()
      .then((data) => setVerdict(data as DailyVerdictResponse))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <Card className="border-2">
        <CardContent className="p-6 flex items-center gap-3 text-sm text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Checking how risky the market is today...
        </CardContent>
      </Card>
    );
  }
  if (!v) return null;

  const style = STYLES[v.verdict];
  const Icon = style.icon;

  return (
    <Card className={`border-2 ${style.border} ${style.bg}`}>
      <CardContent className="p-5 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div className="flex items-center gap-4">
            <div className={`${style.pill} text-white rounded-xl p-3`}><Icon className="h-7 w-7" /></div>
            <div>
              <p className="text-sm text-muted-foreground">Market risk, {day(v.date)}</p>
              <p className={`text-2xl font-bold ${style.text}`}>{v.label}</p>
            </div>
          </div>
          {v.expected_range_pct != null && v.recommended_position_size_pct != null && (
            <div className="flex gap-8">
              <div>
                <p className="text-sm text-muted-foreground">Expected Nifty range</p>
                <p className={`text-2xl font-bold tabular-nums ${style.text}`}>{v.expected_range_pct.toFixed(2)}%</p>
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Position size</p>
                <p className={`text-2xl font-bold tabular-nums ${style.text}`}>{Math.round(v.recommended_position_size_pct * 100)}%</p>
              </div>
            </div>
          )}
        </div>

        <p className={`rounded-lg p-3 font-medium leading-relaxed ${statusColors.surfaceInset} ${style.text}`}>{v.action}</p>

        {v.notes.length > 0 && (
          <div>
            <p className="text-sm font-medium mb-1">Also worth knowing <span className="font-normal text-muted-foreground">(does not change the colour)</span></p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              {v.notes.map((n) => (
                <div key={n.topic} className="contents">
                  <dt className="text-muted-foreground">{n.topic}</dt>
                  <dd>{n.text}</dd>
                </div>
              ))}
            </dl>
          </div>
        )}

        <Button size="sm" variant="ghost" className="-ml-2" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? <ChevronUp className="h-3 w-3 mr-1" /> : <ChevronDown className="h-3 w-3 mr-1" />}
          {expanded ? "Hide details" : "How this is calculated"}
        </Button>

        {expanded && (
          <div className="space-y-2 text-sm text-muted-foreground max-w-prose">
            {v.reasons.length > 0 && <ul className="list-disc pl-5">{v.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
            <p>
              Those give the expected range from the day&apos;s high to its low. Up to {v.thresholds.yellow_above}% is normal, {v.thresholds.red_from}% or more is high risk.
              Above {v.thresholds.yellow_above}%, position size shrinks in proportion.
            </p>
            {v.history && (
              <p>
                From 2018 to 2026, {v.history.days_pct}% of days had this colour. Nifty closed more than 1.5% up or down on {v.history.big_move_pct}% of them, and more than 1.5% down on {v.history.big_drop_pct}%.
              </p>
            )}
            <p>This measures how much prices may move, not which way. It is not a signal to buy or sell.</p>
            {v.data_until && <p>Uses prices up to {day(v.data_until)}.</p>}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
