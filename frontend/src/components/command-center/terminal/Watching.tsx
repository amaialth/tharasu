"use client";

/** Every instrument the strategies follow: open trades first, then those nearest to leaving their range, then those already out of it. Choosing one moves the chart to it. */

import { useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { Input } from "@/components/ui/input";
import { Panel } from "@/components/kit/Panel";
import { price, shortName, strategyBook, strategyName, type BookFilter, type Inst, type Strategy } from "@/components/command-center/terminal/types";

type Row = Inst & { key: string; strat: string; away: number | null; rank: number; also: number };

const PHASE: Record<string, { label: string; tone: string; rank: number }> = {
  in: { label: "in a trade", tone: "font-semibold text-gain", rank: 0 },
  closing: { label: "closing", tone: "font-semibold text-caution", rank: 1 },
  pending: { label: "entering", tone: "font-semibold text-caution", rank: 1 },
  await_quote: { label: "entering", tone: "font-semibold text-caution", rank: 1 },
  range: { label: "forming range", tone: "text-primary", rank: 2 },
  wait: { label: "waiting", tone: "text-muted-foreground", rank: 3 },
  done: { label: "done today", tone: "text-muted-foreground", rank: 5 },
  off: { label: "off", tone: "text-muted-foreground", rank: 6 },
};
const FIRST = 12;

function toRow(i: Inst, strat: string): Row {
  const { last, hi, lo } = i;
  const away = last && hi != null && lo != null ? (last > hi || last < lo ? 0 : (Math.min(hi - last, last - lo) / last) * 100) : null;
  return { ...i, key: i.signal ?? i.id, strat, away, rank: PHASE[i.phase ?? ""]?.rank ?? 4, also: 0 };
}

function Place({ row }: { row: Row }) {
  if (row.hi == null || row.lo == null || row.last == null) return <span className="text-muted-foreground">no range</span>;
  const wide = row.hi - row.lo || 1;
  // The range fills the middle half, so a price outside it still shows how far out it is.
  const at = Math.min(100, Math.max(0, 25 + ((row.last - row.lo) / wide) * 50));
  const text = row.last > row.hi ? "above range" : row.last < row.lo ? "below range" : `${row.away?.toFixed(2)}% to break`;
  return (
    <span className="flex items-center gap-2">
      <span aria-hidden className="relative h-1 w-14 shrink-0 rounded-full bg-border">
        <span className="absolute inset-y-0 left-1/4 w-1/2 bg-primary/45" />
        <span className="absolute -top-1 h-3 w-1 -translate-x-1/2 rounded-full bg-foreground transition-[left] duration-500 ease-out-expo" style={{ left: `${at}%` }} />
      </span>
      <span className="whitespace-nowrap">{text}</span>
    </span>
  );
}

export function Watching({ strategies, book, focus, onFocus, running, className }: {
  strategies: Strategy[]; book: BookFilter; focus: string; onFocus: (id: string, strat: string) => void; running: boolean; className?: string;
}) {
  const [query, setQuery] = useState("");
  const [strat, setStrat] = useState("");
  const [all, setAll] = useState(false);
  const usable = strategies.filter((s) => s.instruments.length && (book === "all" || strategyBook(s.name) === book));
  const picked = usable.some((s) => s.name === strat) ? strat : "";

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const sorted = strategies
      .filter((s) => (book === "all" || strategyBook(s.name) === book) && (!picked || s.name === picked))
      .flatMap((s) => s.instruments.map((i) => toRow(i, s.name)))
      .filter((r) => !q || r.key.toLowerCase().includes(q))
      .sort((a, b) => a.rank - b.rank || (a.away || 99) - (b.away || 99) || a.key.localeCompare(b.key));
    // Several strategies follow the same stock: show it once, by whichever is furthest along.
    const once = new Map<string, Row>();
    for (const row of sorted) {
      const first = once.get(row.key);
      if (first) first.also += 1;
      else once.set(row.key, row);
    }
    return [...once.values()];
  }, [strategies, book, picked, query]);
  const shown = all ? rows : rows.slice(0, FIRST);

  return (
    <Panel title="Watching" aside={`${rows.length} instrument${rows.length === 1 ? "" : "s"}`} className={cn("flex flex-col", className)}>
      <div className="flex gap-2 px-4 pb-3">
        <Input aria-label="Find in the watch list" placeholder="Find a stock" value={query} onChange={(e) => setQuery(e.target.value)} className="h-8 min-w-0 flex-1" />
        <select aria-label="Strategy" value={picked} onChange={(e) => setStrat(e.target.value)} className="h-8 min-w-0 flex-1 rounded-md border border-input bg-card px-2 text-sm">
          <option value="">All strategies</option>
          {usable.map((s) => <option key={s.name} value={s.name}>{strategyName(s.name)}</option>)}
        </select>
      </div>
      {rows.length === 0 ? (
        <p className="px-4 pb-4 text-sm text-muted-foreground">{!running ? "The trading node isn't running, so nothing is being watched." : query ? `Nothing matches "${query}".` : "These strategies aren't watching anything yet."}</p>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto max-lg:max-h-[26rem]">
          <ul>
            {shown.map((r) => (
              <li key={`${r.strat}:${r.id}`} className="border-t">
                <button type="button" aria-pressed={r.key === focus} onClick={() => onFocus(r.key, r.strat)}
                  className={cn("grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-3 px-4 py-2 text-left text-sm transition-colors hover:bg-accent/60", r.key === focus && "bg-accent")}>
                  <span className="truncate font-semibold">{shortName(r.key)}</span>
                  <span className="text-right font-stretch-[84%]">{price(r.last)}</span>
                  <span className="truncate text-xs" title={r.also ? `Followed by ${r.also + 1} strategies` : undefined}>
                    <span className="text-muted-foreground">{strategyName(r.strat)}{r.also > 0 && ` +${r.also}`}, </span>
                    <span className={PHASE[r.phase ?? ""]?.tone}>{PHASE[r.phase ?? ""]?.label ?? r.phase ?? "idle"}</span>
                  </span>
                  <span className="text-xs text-muted-foreground"><Place row={r} /></span>
                </button>
              </li>
            ))}
          </ul>
          {rows.length > FIRST && (
            <button type="button" onClick={() => setAll(!all)} className="w-full border-t px-4 py-2 text-sm font-medium text-primary hover:bg-accent/60">
              {all ? "Show fewer" : `Show all ${rows.length}`}
            </button>
          )}
        </div>
      )}
    </Panel>
  );
}
