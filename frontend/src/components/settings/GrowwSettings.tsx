"use client";

import { useCallback, useEffect, useState } from "react";
import { getGrowwStatus, saveGrowwCredentials, removeGrowwCredentials } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Loader2, Eye, EyeOff, Trash2, KeyRound } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/lib/utils";

type GrowwStatus = { configured: boolean; masked_key: string | null };

export function GrowwSettings() {
  const [status, setStatus] = useState<GrowwStatus | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [secret, setSecret] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState<"save" | "remove" | null>(null);

  const load = useCallback(() => {
    getGrowwStatus().then((s) => setStatus(s as GrowwStatus)).catch(() => {});
  }, []);
  useEffect(load, [load]);

  const run = async (kind: "save" | "remove", fn: () => Promise<unknown>, ok: string) => {
    setBusy(kind);
    try {
      setStatus((await fn()) as GrowwStatus);
      toast.success(ok);
      setApiKey("");
      setSecret("");
    } catch (e) {
      toast.error(errorMessage(e, "Groww request failed"));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-3">
          <CardTitle className="flex items-center gap-2 text-lg">
            <KeyRound className="h-4 w-4" /> Groww live prices
          </CardTitle>
          <Badge variant={status?.configured ? "default" : "secondary"}>{status?.configured ? "Saved" : "Not set"}</Badge>
        </div>
        <CardDescription>
          Paste your Groww Trade API key and secret to use Groww as the price feed. They are stored on this machine only and never
          shown again. The feed is read-only: it cannot place orders. Groww needs you to approve the key on its API keys page each day,
          and it needs an active Trading API subscription.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {status?.configured && (
          <p className="text-sm">
            <span className="text-muted-foreground">Saved key</span> <span className="font-mono">{status.masked_key}</span>
          </p>
        )}
        <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
          <Input
            type={show ? "text" : "password"}
            autoComplete="off"
            spellCheck={false}
            placeholder={status?.configured ? "New API key (replaces the saved one)" : "API key"}
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
          />
          <div className="relative">
            <Input
              type={show ? "text" : "password"}
              autoComplete="off"
              spellCheck={false}
              placeholder="API secret"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
            />
            <button
              type="button"
              aria-label={show ? "Hide values" : "Show values"}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground"
              onClick={() => setShow((v) => !v)}
            >
              {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
          <Button
            disabled={!apiKey.trim() || !secret.trim() || busy !== null}
            onClick={() => run("save", () => saveGrowwCredentials(apiKey.trim(), secret.trim()), "Groww credentials saved")}
          >
            {busy === "save" ? <Loader2 className="h-4 w-4 animate-spin" /> : "Save"}
          </Button>
        </div>
        {status?.configured && (
          <Button variant="outline" size="sm" disabled={busy !== null} onClick={() => run("remove", removeGrowwCredentials, "Groww credentials removed")}>
            <Trash2 className="mr-1 h-4 w-4" /> Remove
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
