"use client";

import { useEffect, useState } from "react";
import { getWatchlist, addToWatchlist, removeFromWatchlist } from "@/lib/api";
import type { WatchlistItem } from "@/lib/types";
import { Change } from "@/components/kit/Change";
import { Panel, PanelNote, SkeletonRows } from "@/components/kit/Panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Plus, X } from "lucide-react";
import { toast } from "sonner";
import Link from "next/link";

export function Watchlist() {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [newTicker, setNewTicker] = useState("");
  const [loading, setLoading] = useState(true);

  // Fetches the list; callers that need the spinner set `loading` first.
  const fetchItems = () => {
    getWatchlist()
      .then((data) => setItems(data as WatchlistItem[]))
      .catch(() => toast.error("Failed to load watchlist"))
      .finally(() => setLoading(false));
  };

  const refresh = () => {
    setLoading(true);
    fetchItems();
  };

  useEffect(() => { fetchItems(); }, []);

  const handleAdd = async () => {
    if (!newTicker.trim()) return;
    try {
      await addToWatchlist(newTicker.trim());
      setNewTicker("");
      refresh();
      toast.success(`Added ${newTicker.toUpperCase()} to watchlist`);
    } catch {
      toast.error("Failed to add ticker");
    }
  };

  const handleRemove = async (ticker: string) => {
    try {
      await removeFromWatchlist(ticker);
      refresh();
    } catch {
      toast.error("Failed to remove ticker");
    }
  };

  return (
    <Panel title="Watchlist">
      <form className="flex gap-2 px-4 pb-3" onSubmit={(e) => { e.preventDefault(); handleAdd(); }}>
        <Input placeholder="Add a ticker, such as RELIANCE" aria-label="Ticker to add" value={newTicker} onChange={(e) => setNewTicker(e.target.value)} />
        <Button type="submit" size="icon" aria-label="Add to watchlist"><Plus /></Button>
      </form>
      {loading && items.length === 0 ? <SkeletonRows rows={3} /> : items.length === 0 ? (
        <PanelNote>Nothing here yet. Stocks you add are starred when they show up in Picks.</PanelNote>
      ) : (
        <ul className="divide-y border-t">
          {items.map((item, i) => (
            <li key={item.ticker} className="row-in group flex items-center gap-3 py-1.5 pr-2 pl-4 hover:bg-muted/60" style={{ "--i": i } as React.CSSProperties}>
              <Link href={`/analysis?ticker=${encodeURIComponent(item.ticker)}`} className="min-w-0 flex-1 hover:text-primary">
                <span className="font-semibold">{item.ticker}</span>
                <span className="block truncate text-sm text-muted-foreground">{item.name}</span>
              </Link>
              <span className="text-right">
                {item.price ? item.price.toLocaleString("en-IN", { minimumFractionDigits: 2 }) : "-"}
                <span className="block text-sm"><Change value={item.change_percent} /></span>
              </span>
              <Button variant="ghost" size="icon-sm" aria-label={`Remove ${item.ticker}`} onClick={() => handleRemove(item.ticker)}><X /></Button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
