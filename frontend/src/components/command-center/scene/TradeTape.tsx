"use client";

/**
 * Paper trades as they happen, over the Mission control scene.
 *
 * Polls the intraday positions feed every 3 s. A position that wasn't there
 * before pops up as a card (BUY or SELL, entry, stop, target) and then settles
 * into the table, whose row glows for a moment so the eye follows it in. A stop
 * or target that moves flashes in the table, with where the stop started. A
 * position that closes pops up once more with how it ended (target, stop,
 * trailing stop, scratch, time stop, square-off) and joins today's closed list.
 *
 * The first load fills the table without popping anything: only changes pop.
 */

import { useEffect, useRef, useState } from "react";
import { getIntradayPositions } from "@/lib/api";
import { formatIstTime } from "@/lib/ist";

type Row = {
  id: string;
  book: string;
  instrument: string;
  side: "LONG" | "SHORT";
  units: number;
  entry: number;
  mark?: number | null;
  stop: number | null;
  first_stop?: number | null;
  target: number | null;
  unrealized?: number | null;
  pnl_pct?: number;
  entry_ts: string | null;
  exit?: number | null;
  reason?: string | null;
  pnl?: number | null;
  exit_ts?: string | null;
  extensions?: number | null;
};
type Feed = { live: boolean; positions: Row[]; closed_today?: Row[]; unrealized_total: number; realised_total: number };
type Pop = { key: string; kind: "open" | "close"; row: Row; born: number };

const POP_MS = 4500;
const FLASH_MS = 2500;
const BOOK: Record<string, string> = { futures: "FUT", equity: "EQ", options: "OPT" };
const name = (id: string) => id.replace(/\.(NSE|NFO)$/, "");
const px = (n: number | null | undefined) =>
  n == null ? "-" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const rs = (n: number | null | undefined) =>
  n == null ? "-" : `${n < 0 ? "-" : n > 0 ? "+" : ""}₹${Math.abs(Math.round(n)).toLocaleString("en-IN")}`;
const tone = (n: number | null | undefined) => ((n ?? 0) < 0 ? "text-[#F43F5E]" : (n ?? 0) > 0 ? "text-[#10B981]" : "text-[#94A3B8]");
const buySell = (side: string) => (side === "SHORT" ? "SELL" : "BUY");
const REASON_TONE: Record<string, string> = {
  target: "#10B981",
  "trailing stop": "#38BDF8",
  scratch: "#F59E0B",
  "time stop": "#F59E0B",
  stop: "#F43F5E",
  squareoff: "#94A3B8",
};

function SideBadge({ side }: { side: string }) {
  const sell = side === "SHORT";
  return (
    <span
      className="rounded px-1.5 py-0.5 text-[11px] font-bold tracking-wider"
      style={{ background: sell ? "rgba(244,63,94,0.18)" : "rgba(16,185,129,0.18)", color: sell ? "#F43F5E" : "#10B981" }}
    >
      {buySell(side)}
    </span>
  );
}

function PopCard({ pop }: { pop: Pop }) {
  const r = pop.row;
  const closing = pop.kind === "close";
  const colour = closing ? REASON_TONE[r.reason ?? ""] ?? "#94A3B8" : r.side === "SHORT" ? "#F43F5E" : "#10B981";
  return (
    <div
      className="animate-in fade-in-0 zoom-in-90 slide-in-from-right-8 duration-500 w-72 rounded-xl border bg-[#080C14]/85 p-4 backdrop-blur-md"
      style={{ borderColor: `${colour}88`, boxShadow: `0 0 32px ${colour}44` }}
    >
      <div className="flex items-center justify-between">
        <span className="text-[11px] uppercase tracking-[0.2em] text-[#64748B]">
          {closing ? "position closed" : "new position"} · {BOOK[r.book] ?? r.book}
        </span>
        <SideBadge side={r.side} />
      </div>
      <div className="mt-1 text-lg font-semibold text-[#E2E8F0]">{name(r.instrument)}</div>
      {closing ? (
        <div className="mt-2 space-y-1 text-[12px]">
          <div className="flex justify-between"><span className="text-[#64748B]">Exit</span><span>{px(r.exit)} <span style={{ color: colour }}>({r.reason})</span></span></div>
          <div className="flex justify-between"><span className="text-[#64748B]">Entry</span><span>{px(r.entry)}</span></div>
          <div className="flex justify-between"><span className="text-[#64748B]">P&amp;L after fees</span><span className={tone(r.pnl)}>{rs(r.pnl)}</span></div>
        </div>
      ) : (
        <div className="mt-2 grid grid-cols-3 gap-2 text-[12px]">
          <div><div className="text-[#64748B]">Entry</div><div>{px(r.entry)}</div></div>
          <div><div className="text-[#64748B]">Stop</div><div className="text-[#F43F5E]">{px(r.stop)}</div></div>
          <div><div className="text-[#64748B]">Target</div><div className="text-[#10B981]">{px(r.target)}</div></div>
        </div>
      )}
      <div className="mt-2 text-[11px] text-[#475569]">{r.units} units · paper</div>
    </div>
  );
}

export function TradeTape({ onTotals }: { onTotals?: (open: number, closed: number) => void }) {
  const [feed, setFeed] = useState<Feed | null>(null);
  const [pops, setPops] = useState<Pop[]>([]);
  const [flash, setFlash] = useState<Record<string, number>>({});
  // The clock for fading flashes, advanced by the tick below (render must not read Date.now()).
  const [now, setNow] = useState(0);
  const seen = useRef<Set<string> | null>(null);
  const lastLevels = useRef<Record<string, string>>({});
  const closedSeen = useRef<Set<string>>(new Set());
  const totalsCb = useRef(onTotals);

  useEffect(() => {
    totalsCb.current = onTotals;
  }, [onTotals]);

  useEffect(() => {
    let alive = true;
    const load = () =>
      getIntradayPositions()
        .then((raw) => {
          if (!alive) return;
          const d = raw as Feed;
          const now = Date.now();
          const ids = new Set(d.positions.map((p) => p.id));
          const newPops: Pop[] = [];
          const newFlash: Record<string, number> = {};
          if (seen.current) {
            for (const p of d.positions) {
              if (!seen.current.has(p.id)) {
                newPops.push({ key: `open:${p.id}`, kind: "open", row: p, born: now });
                newFlash[p.id] = now;
              }
            }
            for (const c of d.closed_today ?? []) {
              if (!closedSeen.current.has(c.id)) {
                newPops.push({ key: `close:${c.id}`, kind: "close", row: c, born: now });
                newFlash[c.id] = now;
              }
            }
          }
          for (const p of d.positions) {
            const levels = `${p.stop}|${p.target}`;
            if (lastLevels.current[p.id] && lastLevels.current[p.id] !== levels) newFlash[p.id] = now;
            lastLevels.current[p.id] = levels;
          }
          seen.current = ids;
          for (const c of d.closed_today ?? []) closedSeen.current.add(c.id);
          setFeed(d);
          if (newPops.length) setPops((prev) => [...prev, ...newPops].slice(-4));
          if (Object.keys(newFlash).length) setFlash((prev) => ({ ...prev, ...newFlash }));
          totalsCb.current?.(d.unrealized_total, d.realised_total);
        })
        .catch(() => {});
    load();
    const poll = setInterval(load, 3000);
    // A slow tick retires pop-ups and flashes.
    const tick = setInterval(() => {
      const now = Date.now();
      setPops((prev) => prev.filter((p) => now - p.born < POP_MS));
      setNow(now);
    }, 500);
    return () => {
      alive = false;
      clearInterval(poll);
      clearInterval(tick);
    };
  }, []);

  const rows = feed?.positions ?? [];
  const closed = feed?.closed_today ?? [];
  const glow = (id: string) => {
    const at = flash[id];
    return at && now - at < FLASH_MS ? 1 - (now - at) / FLASH_MS : 0;
  };

  return (
    <>
      {/* Pop-ups, stacked at the right edge of the scene. */}
      <div className="pointer-events-none absolute right-6 top-20 z-20 flex flex-col gap-3">
        {pops.map((p) => (
          <PopCard key={p.key} pop={p} />
        ))}
      </div>

      {/* The live table: open positions, then today's closed trades. */}
      <div className="absolute bottom-16 right-4 z-10 w-[min(760px,58vw)] rounded-xl border border-white/5 bg-[#060A12]/70 p-3 backdrop-blur-md">
        <div className="mb-2 flex items-center justify-between text-[11px] uppercase tracking-[0.2em] text-[#64748B]">
          <span>paper positions {feed && !feed.live ? "· node down, prices stale" : ""}</span>
          <span>
            open <b className={tone(feed?.unrealized_total)}>{rs(feed?.unrealized_total)}</b> · closed today{" "}
            <b className={tone(feed?.realised_total)}>{rs(feed?.realised_total)}</b>
          </span>
        </div>
        {rows.length === 0 && closed.length === 0 ? (
          <div className="py-3 text-center text-[11px] text-[#475569]">No intraday paper trades yet today. New ones pop up here as they open.</div>
        ) : (
          <div className="max-h-[30vh] overflow-y-auto">
            <table className="w-full text-[11px] tabular-nums">
              <thead className="text-[#475569]">
                <tr className="text-left">
                  <th className="pb-1 pr-2 font-normal"> </th>
                  <th className="pb-1 pr-2 font-normal">Instrument</th>
                  <th className="pb-1 pr-2 text-right font-normal">Qty</th>
                  <th className="pb-1 pr-2 text-right font-normal">Entry</th>
                  <th className="pb-1 pr-2 text-right font-normal">Now / exit</th>
                  <th className="pb-1 pr-2 text-right font-normal">Stop</th>
                  <th className="pb-1 pr-2 text-right font-normal">Target</th>
                  <th className="pb-1 pr-2 text-right font-normal">P&amp;L</th>
                  <th className="pb-1 font-normal">Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const g = glow(r.id);
                  const trailed = r.first_stop != null && r.stop != null && Math.abs(r.stop - r.first_stop) > 1e-6;
                  return (
                    <tr key={r.id} className="border-t border-white/5" style={{ background: g ? `rgba(245,158,11,${0.18 * g})` : undefined }}>
                      <td className="py-1 pr-2"><SideBadge side={r.side} /></td>
                      <td className="pr-2 text-[#E2E8F0]">{name(r.instrument)} <span className="text-[#475569]">{BOOK[r.book] ?? r.book}</span></td>
                      <td className="pr-2 text-right">{r.units}</td>
                      <td className="pr-2 text-right">{px(r.entry)}</td>
                      <td className="pr-2 text-right">{px(r.mark)}</td>
                      <td className="pr-2 text-right text-[#F43F5E]">
                        {px(r.stop)}
                        {trailed ? <span className="ml-1 text-[11px] text-[#38BDF8]" title={`first stop ${px(r.first_stop)}`}>trailed from {px(r.first_stop)}</span> : null}
                      </td>
                      <td className="pr-2 text-right text-[#10B981]">{px(r.target)}</td>
                      <td className={`pr-2 text-right ${tone(r.unrealized)}`}>{rs(r.unrealized)}</td>
                      <td className="text-[#94A3B8]">open {r.entry_ts ? `· ${formatIstTime(r.entry_ts)}` : ""}</td>
                    </tr>
                  );
                })}
                {closed.map((r) => {
                  const g = glow(r.id);
                  return (
                    <tr key={r.id} className="border-t border-white/5 opacity-70" style={{ background: g ? `rgba(245,158,11,${0.18 * g})` : undefined }}>
                      <td className="py-1 pr-2"><SideBadge side={r.side} /></td>
                      <td className="pr-2 text-[#CBD5E1]">{name(r.instrument)} <span className="text-[#475569]">{BOOK[r.book] ?? r.book}</span></td>
                      <td className="pr-2 text-right">{r.units}</td>
                      <td className="pr-2 text-right">{px(r.entry)}</td>
                      <td className="pr-2 text-right">{px(r.exit)}</td>
                      <td className="pr-2 text-right text-[#64748B]">{px(r.stop)}</td>
                      <td className="pr-2 text-right text-[#64748B]">
                        {px(r.target)}
                        {r.extensions ? <span className="ml-1 text-[11px] text-[#38BDF8]">moved {r.extensions}x</span> : null}
                      </td>
                      <td className={`pr-2 text-right ${tone(r.pnl)}`}>{rs(r.pnl)}</td>
                      <td>
                        <span style={{ color: REASON_TONE[r.reason ?? ""] ?? "#94A3B8" }}>{r.reason ?? "closed"}</span>
                        {r.exit_ts ? <span className="text-[#475569]"> · {formatIstTime(r.exit_ts)}</span> : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
