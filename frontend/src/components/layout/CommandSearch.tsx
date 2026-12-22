"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Calculator, CandlestickChart, CornerDownLeft, type LucideIcon } from "lucide-react";
import { searchStocks } from "@/lib/api";
import { useShell } from "@/lib/shell-store";
import { cn } from "@/lib/utils";
import { NAV } from "@/components/layout/nav";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { PositionSizeCalculator } from "@/components/PositionSizeCalculator";

type Entry = { key: string; label: string; detail?: string; words: string; icon: LucideIcon; run: () => void };
type Stock = { ticker: string; name: string };

function Search({ close }: { close: () => void }) {
  const router = useRouter();
  const setCalculatorOpen = useShell((s) => s.setCalculatorOpen);
  const [query, setQuery] = useState("");
  const [stocks, setStocks] = useState<Stock[]>([]);
  const [at, setAt] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const latest = useRef("");
  useEffect(() => () => clearTimeout(timer.current), []);

  const go = (href: string) => () => { close(); router.push(href); };

  const type = (value: string) => {
    setQuery(value);
    setAt(0);
    latest.current = value.trim();
    clearTimeout(timer.current);
    if (!latest.current) { setStocks([]); return; }
    timer.current = setTimeout(() => {
      const asked = latest.current;
      searchStocks(asked)
        .then((found) => { if (asked === latest.current) setStocks((found as Stock[]).slice(0, 6)); })
        .catch(() => { if (asked === latest.current) setStocks([]); });
    }, 180);
  };

  const pages: Entry[] = [
    ...NAV.flatMap((n) => [
      { key: n.href, label: n.label, words: "", icon: n.icon, run: go(n.href) },
      ...(n.tabs ?? []).map((t) => ({ key: `${n.href}-${t.id}`, label: t.label, detail: n.label, words: t.words ?? "", icon: n.icon, run: go(`${n.href}?tab=${t.id}`) })),
    ]),
    { key: "calc", label: "Position size calculator", words: "shares risk stop", icon: Calculator, run: () => { close(); setCalculatorOpen(true); } },
  ];
  const q = query.trim().toLowerCase();
  const matches = q ? pages.filter((p) => `${p.label} ${p.detail ?? ""} ${p.words}`.toLowerCase().includes(q)).slice(0, 6) : pages.filter((p) => !p.detail);
  const entries: Entry[] = [
    ...stocks.map((s) => ({ key: `s-${s.ticker}`, label: s.ticker, detail: s.name, words: "", icon: CandlestickChart, run: go(`/analysis?ticker=${encodeURIComponent(s.ticker)}`) })),
    ...matches,
  ];
  const chosen = Math.min(at, entries.length - 1);

  return (
    <>
      <input
        autoFocus
        role="combobox"
        aria-expanded
        aria-controls="search-results"
        aria-activedescendant={entries[chosen] ? `result-${chosen}` : undefined}
        aria-label="Find a stock or page"
        placeholder="Stock name, ticker or page"
        value={query}
        onChange={(e) => type(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            if (entries.length) setAt((chosen + (e.key === "ArrowDown" ? 1 : -1) + entries.length) % entries.length);
          } else if (e.key === "Enter" && entries[chosen]) {
            e.preventDefault();
            entries[chosen].run();
          }
        }}
        className="h-14 w-full border-b bg-transparent px-4 text-lg outline-none placeholder:text-muted-foreground"
      />
      <ul id="search-results" role="listbox" aria-label="Results" className="max-h-[min(24rem,60dvh)] overflow-y-auto p-1.5">
        {entries.map((entry, i) => (
          <li
            key={entry.key}
            id={`result-${i}`}
            ref={i === chosen ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
            role="option"
            aria-selected={i === chosen}
            onPointerMove={() => setAt(i)}
            onClick={entry.run}
            className={cn("flex cursor-pointer items-center gap-3 rounded-md px-3 py-2", i === chosen && "bg-accent text-accent-foreground")}
          >
            <entry.icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <span className="font-medium">{entry.label}</span>
            {entry.detail && <span className="truncate text-sm text-muted-foreground">{entry.detail}</span>}
            {i === chosen && <CornerDownLeft className="ml-auto size-4 shrink-0 text-muted-foreground" aria-hidden />}
          </li>
        ))}
        {entries.length === 0 && <li className="px-3 py-6 text-center text-muted-foreground">Nothing matches &ldquo;{query}&rdquo;. Try the NSE ticker, such as INFY.</li>}
      </ul>
    </>
  );
}

/** Stock and page search, opened with / or Cmd+K, plus the calculator it can open. */
export function CommandSearch() {
  const { searchOpen, setSearchOpen, calculatorOpen, setCalculatorOpen } = useShell();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      const typing = el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
      const slash = e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey;
      const k = e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey);
      if (!slash && !k) return;
      e.preventDefault();
      setSearchOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setSearchOpen]);

  return (
    <>
      <Dialog open={searchOpen} onOpenChange={setSearchOpen}>
        <DialogContent showCloseButton={false} className="top-[12vh] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-xl">
          <DialogTitle className="sr-only">Find a stock or page</DialogTitle>
          <Search close={() => setSearchOpen(false)} />
        </DialogContent>
      </Dialog>
      <PositionSizeCalculator open={calculatorOpen} onClose={() => setCalculatorOpen(false)} />
    </>
  );
}
