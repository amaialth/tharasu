"use client";

import { useCallback, useEffect, useState } from "react";
import { getIntradayWatchlist, refreshIntradayWatchlist, updateIntradayRule } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/lib/utils";

type Pick = { symbol: string; direction: string; score: number };
type Watch = {
  date: string; enabled: boolean; max: number; core: string[];
  today: { generated: string; source: string; symbols: string[]; picks: Pick[] } | null;
};

export function WatchList() {
  const [w, setW] = useState<Watch | null>(null);
  const [max, setMax] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    getIntradayWatchlist().then((d) => setW(d as Watch)).catch(() => {});
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(load, 60000);
    return () => clearInterval(id);
  }, [load]);

  const refresh = async () => {
    setBusy(true);
    try {
      await refreshIntradayWatchlist();
      toast.success("Watch list built for today");
      load();
    } catch (e) {
      toast.error(errorMessage(e, "Could not build the watch list"));
    } finally {
      setBusy(false);
    }
  };

  const save = async (key: string, value: string) => {
    try {
      await updateIntradayRule(key, value);
      setMax(null);
      load();
    } catch (e) {
      toast.error(errorMessage(e, "Not saved"));
    }
  };

  if (!w) return null;
  const picks = w.today?.picks ?? [];
  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-3">
          <CardTitle className="text-lg">Today&apos;s watch list</CardTitle>
          <div className="flex items-center gap-2">
            <Badge variant={w.enabled ? "default" : "secondary"}>{w.enabled ? "On" : "Off"}</Badge>
            <Button size="sm" variant="outline" onClick={() => save("intraday_watch_enabled", w.enabled ? "0" : "1")}>{w.enabled ? "Turn off" : "Turn on"}</Button>
          </div>
        </div>
        <CardDescription>
          The equity strategies always watch the {w.core.length} core stocks. Each morning before the open the recommendation engine adds its
          strongest picks, long or short, so a breakout in one of them can be traded too. The list is built by the scheduler (08:00 to 09:10 IST)
          and the node picks it up within a minute. A stock added after 09:30 has no opening range that day, so it only matters if the list is ready before the open.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1">
            Max picks
            <Input className="w-16 h-8" value={max ?? String(w.max)} onChange={(e) => setMax(e.target.value)} />
            {max != null && <Button size="sm" onClick={() => save("intraday_watch_max", max)}>Save</Button>}
          </label>
          <Button size="sm" variant="outline" disabled={busy} onClick={refresh}>
            {busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : null}Build today&apos;s list now
          </Button>
          {w.today ? (
            <span className="text-muted-foreground">Built {new Date(w.today.generated).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" })} IST from {w.today.source}</span>
          ) : (
            <span className="text-muted-foreground">No list for {w.date} yet</span>
          )}
        </div>
        <div className="flex flex-wrap gap-1">
          {w.core.map((s) => <Badge key={s} variant="secondary">{s}</Badge>)}
          {picks.map((p) => (
            <Badge key={p.symbol} variant={p.score >= 0 ? "default" : "destructive"} title={`${p.direction}, score ${p.score}`}>{p.symbol}</Badge>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
