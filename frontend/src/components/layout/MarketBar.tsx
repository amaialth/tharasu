"use client";

import { useEffect, useState } from "react";
import { Menu, Search } from "lucide-react";
import { getMarketStatus } from "@/lib/api";
import type { MarketStatus } from "@/lib/types";
import { IST_TZ, istClock } from "@/lib/ist";
import { useNow } from "@/lib/useNow";
import { useShell } from "@/lib/shell-store";
import { cn } from "@/lib/utils";
import { Change } from "@/components/kit/Change";
import { RollingNumber } from "@/components/kit/RollingNumber";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { SidebarContent } from "@/components/layout/Sidebar";

const OPEN = 9 * 60 + 15;
const CLOSE = 15 * 60 + 30;
const span = (min: number) => (min >= 60 ? `${Math.floor(min / 60)}h ${min % 60}m` : `${min}m`);

function Session({ status }: { status: MarketStatus | null }) {
  const now = useNow();
  if (!now) return <span className="h-5 w-44" />;
  const { hour, minute, weekday } = istClock(now);
  const at = hour * 60 + minute;
  const tradingDay = status?.is_trading_day ?? (weekday > 0 && weekday < 6);
  const open = tradingDay && at >= OPEN && at < CLOSE;
  const text = open ? `Open, closes in ${span(CLOSE - at)}` : tradingDay && at < OPEN ? `Opens in ${span(OPEN - at)}` : "Closed";
  const clock = now.toLocaleTimeString("en-GB", { timeZone: IST_TZ });
  return (
    <span className="flex items-center gap-2 whitespace-nowrap">
      <span className="relative flex size-2" aria-hidden>
        {open && <span className="live-ping absolute inset-0 rounded-full bg-gain" />}
        <span className={cn("relative size-2 rounded-full", open ? "bg-gain" : "bg-muted-foreground")} />
      </span>
      <span>{text}</span>
      <span className="hidden text-muted-foreground xl:inline">{clock} IST</span>
    </span>
  );
}

function IndexQuote({ name, quote }: { name: string; quote: MarketStatus["nifty"] }) {
  // Remember the last price so a move can flash once in its direction.
  const [seen, setSeen] = useState({ price: quote.price, move: 0 });
  if (seen.price !== quote.price) setSeen({ price: quote.price, move: Math.sign(quote.price - seen.price) });
  if (!quote.price) return null;
  return (
    <span key={seen.move ? quote.price : "first"} className={cn("flex items-baseline gap-2 rounded px-1 whitespace-nowrap", seen.move > 0 && "flash-gain", seen.move < 0 && "flash-loss")}>
      <span className="text-muted-foreground">{name}</span>
      <RollingNumber className="font-semibold" value={quote.price.toLocaleString("en-IN", { minimumFractionDigits: 2 })} />
      <Change value={quote.change_percent} />
    </span>
  );
}

/** Session, indices and search, on every page. */
export function MarketBar() {
  const [status, setStatus] = useState<MarketStatus | null>(null);
  const [menu, setMenu] = useState(false);
  const setSearchOpen = useShell((s) => s.setSearchOpen);

  useEffect(() => {
    const read = () => {
      if (document.hidden) return;
      getMarketStatus().then((d) => setStatus(d as MarketStatus)).catch(() => {});
    };
    read();
    const id = setInterval(read, 60_000);
    document.addEventListener("visibilitychange", read);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", read);
    };
  }, []);

  return (
    <header className="sticky top-0 z-40 flex h-12 items-center gap-x-5 border-b bg-card px-4 text-sm md:px-6">
      <Sheet open={menu} onOpenChange={setMenu}>
        <SheetTrigger aria-label="Open menu" className="-ml-2 flex size-10 items-center justify-center rounded-md hover:bg-muted lg:hidden">
          <Menu className="size-5" />
        </SheetTrigger>
        <SheetContent side="left" showCloseButton={false} className="w-64! gap-0 border-0 p-0">
          <SheetTitle className="sr-only">Menu</SheetTitle>
          <SidebarContent onNavigate={() => setMenu(false)} />
        </SheetContent>
      </Sheet>

      <Session status={status} />
      {status && (
        <div className="hidden min-w-0 items-center gap-4 md:flex">
          <IndexQuote name="Nifty 50" quote={status.nifty} />
          <span className="hidden xl:block"><IndexQuote name="Bank Nifty" quote={status.banknifty} /></span>
        </div>
      )}

      <button
        type="button"
        onClick={() => setSearchOpen(true)}
        aria-label="Find a stock or page"
        className="ml-auto flex h-8 items-center gap-2 rounded-md border border-input px-2.5 text-muted-foreground transition-colors hover:border-ring hover:text-foreground sm:w-56"
      >
        <Search className="size-4" aria-hidden />
        <span className="hidden sm:inline">Find a stock or page</span>
        <kbd className="ml-auto hidden rounded-sm bg-muted px-1.5 font-sans sm:inline">/</kbd>
      </button>
    </header>
  );
}
