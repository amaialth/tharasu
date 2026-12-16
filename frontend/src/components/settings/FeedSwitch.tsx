"use client";

import { useCallback, useEffect, useState } from "react";
import { getFeed, setFeed } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Loader2, Radio } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/lib/utils";

type Provider = "upstox" | "kite" | "groww";
type FeedState = {
  provider: Provider;
  node: { running: boolean; provider: Provider | null; open_positions: number };
  upstox: { configured: boolean; expired: boolean };
  kite: { configured: boolean; connected_today: boolean };
  groww: { configured: boolean };
};
type SwitchResult = FeedState & { restarted: boolean; note: string };

const NAMES: Record<Provider, string> = { upstox: "Upstox", kite: "Kite", groww: "Groww" };

export function FeedSwitch() {
  const [state, setState] = useState<FeedState | null>(null);
  const [busy, setBusy] = useState<Provider | null>(null);

  const load = useCallback(() => {
    getFeed().then((s) => setState(s as FeedState)).catch(() => {});
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(load, 5000);          // the node takes a few seconds to come back after a switch
    return () => clearInterval(id);
  }, [load]);

  // What is wrong with a feed's login, in words. null = ready to use.
  const problem = (p: Provider): string | null => {
    if (!state) return null;
    if (p === "upstox") return !state.upstox.configured ? "no token saved" : state.upstox.expired ? "token expired" : null;
    if (p === "groww") return !state.groww.configured ? "no API key saved" : null;
    return !state.kite.configured ? "not set up" : !state.kite.connected_today ? "log in to Kite again today" : null;
  };

  const choose = async (p: Provider) => {
    if (!state || p === state.provider || busy) return;
    let confirmOpen = false;
    if (state.node.running && state.node.open_positions > 0) {
      const n = state.node.open_positions;
      if (!window.confirm(`The node has ${n} open simulated position${n === 1 ? "" : "s"}. Switching restarts it and they will be lost. Switch to ${NAMES[p]} anyway?`)) return;
      confirmOpen = true;
    }
    setBusy(p);
    try {
      const out = (await setFeed(p, confirmOpen)) as SwitchResult;
      setState(out);
      toast.success(out.note);
    } catch (e) {
      toast.error(errorMessage(e, "Could not switch the feed"));
    } finally {
      setBusy(null);
    }
  };

  const live = state?.node.running ? state.node.provider : null;
  const applying = state != null && state.node.running && state.node.provider !== state.provider;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-3">
          <CardTitle className="flex items-center gap-2 text-lg">
            <Radio className="h-4 w-4" /> Live price feed
          </CardTitle>
          <Badge variant={!state?.node.running ? "secondary" : applying ? "outline" : "default"}>
            {!state ? "Loading" : !state.node.running ? "Node stopped" : applying ? "Restarting…" : `Node on ${NAMES[live as Provider] ?? "?"}`}
          </Badge>
        </div>
        <CardDescription>
          Choose which broker streams prices to the paper-trading node. One click switches and restarts the node, so keep a
          fresh login for the feed you pick. Kite tokens expire around 6 AM daily, and Groww keys need approving on Groww each day. All feeds are read-only and cannot place orders.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid gap-2 sm:grid-cols-3">
          {(["upstox", "kite", "groww"] as Provider[]).map((p) => {
            const selected = state?.provider === p;
            const issue = problem(p);
            return (
              <Button
                key={p}
                type="button"
                variant={selected ? "default" : "outline"}
                className="h-auto justify-between py-3"
                disabled={!state || busy !== null}
                aria-pressed={selected}
                onClick={() => choose(p)}
              >
                <span className="text-left">
                  <span className="block font-semibold">{NAMES[p]}</span>
                  <span className={`block text-xs font-normal ${selected ? "opacity-80" : issue ? "text-red-600 dark:text-red-400" : "text-muted-foreground"}`}>
                    {issue ?? "login OK"}
                  </span>
                </span>
                {busy === p ? <Loader2 className="h-4 w-4 animate-spin" /> : selected && <span className="text-xs">Selected</span>}
              </Button>
            );
          })}
        </div>
        {state && problem(state.provider) && (
          <p className="text-xs text-red-600 dark:text-red-400">
            {NAMES[state.provider]} has {problem(state.provider)}, so the node will get no prices from it until that is fixed.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
