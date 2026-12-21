"use client";

import { useEffect, useState } from "react";
import { getVerdictCalibration } from "@/lib/api";
import { errorMessage } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

type Bucket = { n: number; expected_range_pct: number; actual_range_pct: number; big_move_pct: number; big_drop_pct: number; avg_return_pct: number };
// GET /api/verdict-calibration/ (backend/verdict_calibration.py compute_calibration)
type Calibration = {
  lookback_days: number;
  sessions: number;
  actual_vs_expected: number | null;
  by_verdict: Record<string, Bucket>;
  history: Record<string, { days_pct: number; avg_range: number; big_move_pct: number; big_drop_pct: number }>;
  recent: { date: string; verdict: string; expected_range_pct: number; actual_range_pct: number; return_pct: number }[];
};

const COLOURS = [["GREEN", "Normal"], ["YELLOW", "Elevated"], ["RED", "High"]] as const;
const LABEL: Record<string, string> = Object.fromEntries(COLOURS);
const STYLE: Record<string, string> = {
  GREEN: "bg-green-50 text-green-700 border-green-300 dark:bg-green-950/40 dark:text-green-300 dark:border-green-800",
  YELLOW: "bg-yellow-50 text-yellow-700 border-yellow-300 dark:bg-yellow-950/40 dark:text-yellow-300 dark:border-yellow-800",
  RED: "bg-red-50 text-red-700 border-red-300 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800",
};
const pct = (n: number, sign = false) => `${sign && n > 0 ? "+" : ""}${n.toFixed(2)}%`;
const TH = "px-3 py-2 font-medium text-right";
const TD = "px-3 py-2 text-right tabular-nums";

export default function VerdictCalibrationPage() {
  const [data, setData] = useState<Calibration | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [windowDays, setWindowDays] = useState(365);

  useEffect(() => {
    getVerdictCalibration(windowDays)
      .then((d) => { setData(d as Calibration); setError(null); })
      .catch((e) => setError(errorMessage(e, "Could not load the verdict record")));
  }, [windowDays]);

  return (
    <div className="p-6 space-y-5 max-w-5xl">
      <div className="flex items-start justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold">Verdict calibration</h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-prose">
            The daily verdict says how much Nifty is likely to move. This checks whether it did, using only what was known before each session.
          </p>
        </div>
        <select aria-label="Period" className="border rounded-md bg-background px-2 py-1.5 text-sm" value={windowDays} onChange={(e) => setWindowDays(Number(e.target.value))}>
          <option value={90}>Last 90 days</option>
          <option value={365}>Last year</option>
          <option value={1825}>Last 5 years</option>
        </select>
      </div>

      {error && <p className="text-sm text-red-700 dark:text-red-300">{error}</p>}
      {!data && !error && <p className="text-muted-foreground">Loading...</p>}
      {data && (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Were riskier days really rougher?</CardTitle>
              <CardDescription>
                {data.sessions} sessions. {data.actual_vs_expected != null && <>On a typical day the actual range was {data.actual_vs_expected.toFixed(2)}x the expected one (1.00 is perfect). </>}
                Ranges should rise from Normal to High.
              </CardDescription>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium text-left">Risk</th><th className={TH}>Days</th><th className={TH}>Expected range</th><th className={TH}>Actual range</th>
                    <th className={TH}>Moved over 1.5%</th><th className={TH}>Same, 2018-2026</th><th className={TH}>Average return</th>
                  </tr>
                </thead>
                <tbody>
                  {COLOURS.map(([key, label]) => {
                    const b = data.by_verdict[key];
                    return (
                      <tr key={key} className="border-b last:border-0">
                        <td className="px-3 py-2"><Badge variant="outline" className={STYLE[key]}>{label}</Badge></td>
                        {b ? (
                          <>
                            <td className={TD}>{b.n}</td><td className={TD}>{pct(b.expected_range_pct)}</td><td className={TD}>{pct(b.actual_range_pct)}</td>
                            <td className={TD}>{Math.round(b.big_move_pct)}% of days</td>
                          </>
                        ) : <td colSpan={4} className="px-3 py-2 text-center text-muted-foreground">No such days in this period</td>}
                        <td className={`${TD} text-muted-foreground`}>{data.history[key].big_move_pct}% of days</td>
                        <td className={TD}>{b ? pct(b.avg_return_pct, true) : "-"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="mt-3 text-sm text-muted-foreground">The average return is only there to show that the colour does not tell you which way Nifty will go.</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Latest sessions</CardTitle></CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr><th className="px-3 py-2 font-medium text-left">Date</th><th className="px-3 py-2 font-medium text-left">Risk</th><th className={TH}>Expected range</th><th className={TH}>Actual range</th><th className={TH}>Nifty change</th></tr>
                </thead>
                <tbody>
                  {data.recent.map((r) => (
                    <tr key={r.date} className="border-b last:border-0">
                      <td className="px-3 py-2 tabular-nums">{r.date}</td>
                      <td className="px-3 py-2"><Badge variant="outline" className={STYLE[r.verdict]}>{LABEL[r.verdict]}</Badge></td>
                      <td className={TD}>{pct(r.expected_range_pct)}</td><td className={TD}>{pct(r.actual_range_pct)}</td><td className={TD}>{pct(r.return_pct, true)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
