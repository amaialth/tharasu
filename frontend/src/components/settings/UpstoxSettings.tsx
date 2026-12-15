"use client";

import { useCallback, useEffect, useState } from "react";
import { getUpstoxStatus, saveUpstoxToken, verifyUpstoxToken, removeUpstoxToken } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Loader2, Eye, EyeOff, Trash2, RefreshCw, KeyRound } from "lucide-react";
import { toast } from "sonner";
import { formatIstDateTime } from "@/lib/ist";

type UpstoxStatus = {
  configured: boolean;
  masked_token: string | null;
  read_only_extended: boolean | null;
  expires: string | null;
  days_left: number | null;
  expired: boolean;
  last_verified: string | null;
};

function message(e: unknown, fallback: string) {
  return e instanceof Error && e.message ? e.message : fallback;
}

export function UpstoxSettings() {
  const [status, setStatus] = useState<UpstoxStatus | null>(null);
  const [token, setToken] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState<"save" | "verify" | "remove" | null>(null);

  const load = useCallback(() => {
    getUpstoxStatus().then((s) => setStatus(s as UpstoxStatus)).catch(() => {});
  }, []);
  useEffect(load, [load]);

  const run = async (kind: "save" | "verify" | "remove", fn: () => Promise<unknown>, ok: string) => {
    setBusy(kind);
    try {
      setStatus((await fn()) as UpstoxStatus);
      toast.success(ok);
      if (kind !== "verify") setToken("");
    } catch (e) {
      toast.error(message(e, "Upstox request failed"));
    } finally {
      setBusy(null);
    }
  };

  const tone = !status?.configured ? "secondary" : status.expired ? "destructive" : "default";
  const label = !status?.configured ? "No token" : status.expired ? "Expired" : "Connected (read-only)";

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-3">
          <CardTitle className="flex items-center gap-2 text-lg">
            <KeyRound className="h-4 w-4" /> Upstox live prices
          </CardTitle>
          <Badge variant={tone}>{label}</Badge>
        </div>
        <CardDescription>
          Paste your Upstox read-only (analytics/extended) token. It is checked against Upstox before it is saved,
          stored on this machine only, and never shown again. It can read quotes. It cannot place orders.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {status?.configured && (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-4">
            <div><dt className="text-muted-foreground">Token</dt><dd className="font-mono">{status.masked_token ?? "saved"}</dd></div>
            <div><dt className="text-muted-foreground">Expires</dt><dd>{status.expires ?? "unknown"}{status.days_left != null && ` (${status.days_left} days)`}</dd></div>
            <div><dt className="text-muted-foreground">Type</dt><dd>{status.read_only_extended ? "Read-only extended" : "Unknown"}</dd></div>
            <div><dt className="text-muted-foreground">Last checked</dt><dd>{status.last_verified ? `${formatIstDateTime(status.last_verified)} IST` : "never"}</dd></div>
          </dl>
        )}
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Input
              type={show ? "text" : "password"}
              autoComplete="off"
              spellCheck={false}
              placeholder={status?.configured ? "Paste a new token to replace the saved one" : "Paste Upstox token"}
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
            <button
              type="button"
              aria-label={show ? "Hide token" : "Show token"}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground"
              onClick={() => setShow((v) => !v)}
            >
              {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
          <Button disabled={!token.trim() || busy !== null} onClick={() => run("save", () => saveUpstoxToken(token.trim()), "Token verified and saved")}>
            {busy === "save" ? <Loader2 className="h-4 w-4 animate-spin" /> : "Save"}
          </Button>
        </div>
        {status?.configured && (
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={busy !== null} onClick={() => run("verify", verifyUpstoxToken, "Upstox accepted the token")}>
              {busy === "verify" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="mr-1 h-4 w-4" />} Test now
            </Button>
            <Button variant="outline" size="sm" disabled={busy !== null} onClick={() => run("remove", removeUpstoxToken, "Token removed")}>
              <Trash2 className="mr-1 h-4 w-4" /> Remove
            </Button>
          </div>
        )}
        <p className="text-xs text-muted-foreground">
          Create the token in the Upstox developer console (account.upstox.com/developer/apps). Prices fall back to Zerodha Kite, then delayed Yahoo, if this is missing or expired.
        </p>
      </CardContent>
    </Card>
  );
}
