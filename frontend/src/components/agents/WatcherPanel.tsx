"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getWatcher, setWatcher } from "@/lib/api";
import { errorMessage } from "@/lib/utils";

interface Entry {
  symbol: string;
  state: string;
  source: string;
  reason: string;
  signal: string | null;
  outcome: string | null;
}

interface WatcherState {
  enabled: boolean;
  trade: boolean;
  cap: number;
  used: number;
  entries: Entry[];
}

export function WatcherPanel() {
  const [state, setState] = useState<WatcherState | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const load = () =>
      getWatcher()
        .then((r) => {
          setState(r as WatcherState);
          setError("");
        })
        .catch((e) => setError(errorMessage(e, "Could not load the watcher")));
    load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, []);

  const save = async (settings: { enabled?: boolean; trade?: boolean }) => {
    try {
      setState((await setWatcher(settings)) as WatcherState);
    } catch (e) {
      toast.error(errorMessage(e, "Could not change the watcher"));
    }
  };

  const toggleTrade = () => {
    if (!state) return;
    if (!state.trade && !window.confirm("Let the watcher open paper trades on an agent BUY?")) return;
    void save({ trade: !state.trade });
  };

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>
          Agent watcher
          {state && <span className="ml-2 text-sm font-normal text-muted-foreground">{state.used} of {state.cap} analyses today</span>}
        </CardTitle>
        {state && (
          <div className="flex gap-2">
            <Button size="sm" variant={state.enabled ? "default" : "outline"} aria-pressed={state.enabled} onClick={() => void save({ enabled: !state.enabled })}>
              Watching: {state.enabled ? "on" : "off"}
            </Button>
            <Button size="sm" variant={state.trade ? "default" : "outline"} aria-pressed={state.trade} onClick={toggleTrade}>
              Paper trading: {state.trade ? "on" : "off"}
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent>
        {error && <p className="text-sm text-destructive">{error}</p>}
        {state && state.entries.length === 0 && <p className="text-sm text-muted-foreground">Nothing queued today.</p>}
        {state && state.entries.length > 0 && (
          <ul className="max-h-64 space-y-1 overflow-y-auto text-sm">
            {state.entries.map((e) => (
              <li key={e.symbol} className="flex flex-wrap gap-x-2">
                <span className="font-medium">{e.symbol}</span>
                <span className="text-muted-foreground">{e.state}</span>
                <span>{e.reason}</span>
                {e.outcome && <span className="text-muted-foreground">({e.outcome})</span>}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
