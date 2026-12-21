"use client";

import { useEffect, useState } from "react";
import { RotateCcw } from "lucide-react";
import { getChartData, getCurrentRegime, getDailyVerdict } from "@/lib/api";
import { cn } from "@/lib/utils";
import { PriceLine, type PricePoint } from "@/components/kit/PriceLine";
import { RollingNumber } from "@/components/kit/RollingNumber";

// GET /api/daily-verdict/ (backend/daily_verdict.py compute_daily_verdict).
type Verdict = {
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

// GET /api/regime/current (backend/market_regime.py classify_regime_for_date).
type Regime = { regime: "BULL" | "BEAR" | "SIDEWAYS" | "HIGH_VOL" | "UNKNOWN"; reasoning: string; annualized_vol_pct?: number; vol_baseline_pct?: number };

const REGIME: Record<Regime["regime"], { name: string; means: string }> = {
  BULL: { name: "Bull", means: "Trend favors longs. Breakout signals reliable." },
  BEAR: { name: "Bear", means: "Trend favors shorts. Bounce signals fail more often." },
  SIDEWAYS: { name: "Sideways", means: "Range-bound. Mean-reversion works, breakouts fakeout." },
  HIGH_VOL: { name: "High vol", means: "Extreme moves. Reduce size. Most signals less reliable." },
  UNKNOWN: { name: "Unknown", means: "Insufficient data to classify." },
};

const MIN = 0.3;
const MAX = 2.7;
const pos = (v: number) => ((Math.min(MAX, Math.max(MIN, v)) - MIN) / (MAX - MIN)) * 100;
const day = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();

/**
 * How far Nifty is likely to move today, and the position size that fits.
 *
 * The gauge can be dragged to see what another day would mean. It applies the
 * published rule (backend/market_risk.py): size = caution limit / expected
 * range, at most 100%. Letting go does not change anything outside this panel.
 */
export function RiskHero() {
  const [v, setVerdict] = useState<Verdict | null>(null);
  const [regime, setRegime] = useState<Regime | null>(null);
  const [nifty, setNifty] = useState<PricePoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [trial, setTrial] = useState<number | null>(null);

  useEffect(() => {
    getDailyVerdict().then((d) => setVerdict(d as Verdict)).catch(() => {}).finally(() => setLoading(false));
    getCurrentRegime().then((d) => setRegime(d as Regime)).catch(() => {});
    getChartData("^NSEI").then((d) => setNifty((d as { data?: PricePoint[] }).data ?? [])).catch(() => {});
  }, []);

  if (loading) return <div className="h-80 animate-pulse rounded-lg bg-[var(--hero)] opacity-80" role="status" aria-label="Checking how risky the market is today" />;
  if (!v) return <p className="rounded-lg border bg-card p-5 text-muted-foreground">Today&apos;s risk could not be loaded. Check that the backend is running, then reload the page.</p>;

  const { yellow_above: caution, red_from: high } = v.thresholds;
  const real = v.expected_range_pct;
  const range = trial ?? real;
  const trying = trial != null && trial !== real;
  const size = range == null ? null : trying ? Math.min(1, caution / range) : v.recommended_position_size_pct;
  const level = range == null ? null : range >= high ? 2 : range > caution ? 1 : 0;
  const headline = trying ? ["Normal risk", "Elevated risk", "High risk"][level ?? 0] : sentence(v.label);
  const width = range == null ? 100 : 78 + (pos(range) / 100) * 47;

  return (
    <section
      aria-label="Market risk today"
      className="overflow-hidden rounded-lg text-white"
      style={{ background: "linear-gradient(165deg, var(--hero), var(--hero-deep))" }}
    >
      <div className="grid gap-x-10 gap-y-6 p-5 md:p-7 xl:grid-cols-[1.15fr_1fr]">
        <div className="flex min-w-0 flex-col">
          <p className="text-[var(--hero-muted)]">{trying ? "If Nifty were to swing this much" : day(v.date)}</p>
          {/* Wide letters for a wide day, narrow for a quiet one. */}
          <h2 className="headline-width mt-1 text-[clamp(2.5rem,5.4vw,4.25rem)] leading-[0.98] font-extrabold tracking-[-0.02em]" style={{ "--w": `${width}%` } as React.CSSProperties}>
            {headline}
          </h2>
          <p className="mt-3 min-h-[2.9em] max-w-[58ch] text-base text-[var(--hero-muted)]" aria-live="polite">
            {trying && range != null && size != null
              ? size < 1
                ? `A ${range.toFixed(2)}% range calls for about ${Math.round(size * 100)}% of your usual size, to keep the money at risk the same.`
                : `A ${range.toFixed(2)}% range is an ordinary day. Your usual size fits.`
              : v.action}
          </p>

          {range != null && size != null && (
            <div className="mt-auto grid gap-x-8 gap-y-4 pt-4 sm:grid-cols-[1fr_auto] sm:items-end">
              <div>
                <div className="flex h-7 items-center justify-between gap-3">
                  <span>Expected Nifty range <strong className="font-semibold"><RollingNumber value={`${range.toFixed(2)}%`} /></strong></span>
                  <button
                    type="button"
                    onClick={() => setTrial(null)}
                    className={cn("flex items-center gap-1.5 rounded px-2 py-0.5 text-sm transition-opacity hover:bg-white/10", !trying && "invisible opacity-0")}
                  >
                    <RotateCcw className="size-3.5" aria-hidden /> Today
                  </button>
                </div>
                <div className="relative h-9">
                  <div className="absolute inset-x-0 top-2.5 flex h-4 gap-0.5 overflow-hidden rounded-[4px]" aria-hidden>
                    <span className="bg-green-500" style={{ width: `${pos(caution)}%` }} />
                    <span className="bg-amber-400" style={{ width: `${pos(high) - pos(caution)}%` }} />
                    <span className="flex-1 bg-red-500" />
                  </div>
                  {trying && real != null && <span aria-hidden className="absolute top-1 h-7 w-0.5 -translate-x-1/2 bg-white/60" style={{ left: `${pos(real)}%` }} />}
                  <input
                    type="range"
                    min={MIN}
                    max={MAX}
                    step={0.01}
                    value={range}
                    onChange={(e) => setTrial(Number(e.target.value))}
                    aria-label="Try another expected range"
                    aria-valuetext={`${range.toFixed(2)}%, position size ${Math.round(size * 100)}%`}
                    className="gauge absolute inset-x-0 top-0 h-9"
                  />
                </div>
                <div className="relative h-5 text-sm text-[var(--hero-muted)]">
                  <span className="absolute left-0">Quiet</span>
                  <span className="absolute -translate-x-1/2" style={{ left: `${pos(caution)}%` }}>{caution}% caution</span>
                  <span className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${pos(high)}%` }}>{high}% high</span>
                </div>
              </div>
              <div className="sm:min-w-28 sm:text-right">
                <p className="text-sm text-[var(--hero-muted)]">Position size</p>
                <p className="text-6xl leading-none font-extrabold font-stretch-[78%]"><RollingNumber value={`${Math.round(size * 100)}`} />%</p>
              </div>
            </div>
          )}
        </div>

        <div className="flex min-w-0 flex-col gap-5">
          {nifty.length > 1 ? <PriceLine points={nifty} label="Nifty 50" height={150} /> : <div className="h-44" />}
          {regime && (
            <dl className="mt-auto grid grid-cols-[auto_auto_1fr] items-baseline gap-x-7 border-t border-[var(--hero-line)] pt-4">
              <div>
                <dt className="text-sm text-[var(--hero-muted)]">Trend</dt>
                <dd className="text-xl font-bold">{REGIME[regime.regime].name}</dd>
              </div>
              {regime.annualized_vol_pct != null && (
                <div title={`Usual level ${regime.vol_baseline_pct}%`}>
                  <dt className="text-sm text-[var(--hero-muted)]">Volatility</dt>
                  <dd className="text-xl font-bold">{regime.annualized_vol_pct}%</dd>
                </div>
              )}
              <dd className="text-sm text-[var(--hero-muted)]" title={regime.reasoning}>{REGIME[regime.regime].means}</dd>
            </dl>
          )}
        </div>
      </div>

      <details className="group border-t border-[var(--hero-line)]">
        <summary className="cursor-pointer px-5 py-3 text-sm text-[var(--hero-muted)] hover:text-white md:px-7">How this is worked out, and what else to know</summary>
        <div className="unfold grid gap-x-10 gap-y-4 px-5 pb-6 md:px-7 xl:grid-cols-2">
          <div className="max-w-prose space-y-2 text-[var(--hero-muted)]">
            {v.reasons.length > 0 && <ul className="list-disc pl-5">{v.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
            <p>
              Those give the expected range from the day&apos;s high to its low. Up to {caution}% is normal, {high}% or more is high risk. Above {caution}%, position size shrinks in proportion.
            </p>
            {v.history && (
              <p>
                From 2018 to 2026, {v.history.days_pct}% of days had this colour. Nifty closed more than 1.5% up or down on {v.history.big_move_pct}% of them, and more than 1.5% down on {v.history.big_drop_pct}%.
              </p>
            )}
            <p>This measures how much prices may move, not which way. It is not a signal to buy or sell.{v.data_until && ` Uses prices up to ${day(v.data_until)}.`}</p>
          </div>
          {v.notes.length > 0 && (
            <dl className="grid content-start grid-cols-[auto_1fr] gap-x-5 gap-y-2">
              {v.notes.map((n) => (
                <div key={n.topic} className="contents">
                  <dt className="text-[var(--hero-muted)]">{n.topic}</dt>
                  <dd>{n.text}</dd>
                </div>
              ))}
              <dd className="col-span-2 text-sm text-[var(--hero-muted)]">These do not change the risk level.</dd>
            </dl>
          )}
        </div>
      </details>
    </section>
  );
}
