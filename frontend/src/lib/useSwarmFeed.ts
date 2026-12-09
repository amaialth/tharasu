"use client";

/** Everything below reads the same live feed: bootstrap once, events forever. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Bootstrap, SwarmEvent } from "@/lib/commandCenterTypes";

function apiBase(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/$/, "");
  if (configured) return configured;
  if (typeof window === "undefined") return "http://localhost:8000";
  const { hostname, origin } = window.location;
  const here = hostname.replace(/^\[|\]$/g, "");
  const local = ["localhost", "127.0.0.1", "::1"].includes(here);
  // Local two-process setup: Next on :3000, the API on :8000.
  return local ? `http://${hostname.includes(":") ? `[${here}]` : here}:8000` : origin;
}

/** Frames kept in memory. The panels are terminals, not a scrollback viewer. */
const MAX_EVENTS = 600;

export type ConnectionState = "connecting" | "live" | "reconnecting" | "offline";

export interface NodeStat {
  state: string;
  confidence: number | null;
  latency: number | null;
  tokens: number;
  lastAt: string;
}

export function useSwarmFeed() {
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null);
  const [events, setEvents] = useState<SwarmEvent[]>([]);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [lastAt, setLastAt] = useState<number | null>(null);

  // EventSource replays the ring buffer after a reconnect. Without this guard
  // the debate panel would print every argument twice.
  const highestSeq = useRef(0);

  const merge = useCallback((incoming: SwarmEvent[]) => {
    const fresh = incoming.filter((e) => (e.seq ?? 0) > highestSeq.current);
    if (!fresh.length) return;
    highestSeq.current = fresh[fresh.length - 1].seq;
    setEvents((prev) => [...prev, ...fresh].slice(-MAX_EVENTS));
    setLastAt(Date.now());
  }, []);

  const loadBootstrap = useCallback(async () => {
    const response = await fetch(`${apiBase()}/api/command-center/bootstrap`);
    if (!response.ok) throw new Error(`bootstrap ${response.status}`);
    const body = (await response.json()) as Bootstrap;
    setBootstrap(body);
    const seeded = body.events ?? [];
    if (seeded.length) {
      highestSeq.current = seeded[seeded.length - 1].seq;
      setEvents(seeded.slice(-MAX_EVENTS));
      setLastAt(Date.now());
    }
    return body;
  }, []);

  useEffect(() => {
    let cancelled = false;

    loadBootstrap()
      .then(() => undefined)
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      });

    const source = new EventSource(`${apiBase()}/api/command-center/stream?since_seq=0`);
    source.onopen = () => {
      setConnection("live");
      setError(null);
    };
    source.onerror = () => {
      // EventSource retries on its own; say so instead of pretending to be live.
      setConnection((current) => (current === "live" ? "reconnecting" : "offline"));
    };
    source.addEventListener("swarm", (message) => {
      try {
        merge([JSON.parse((message as MessageEvent).data) as SwarmEvent]);
      } catch {
        // A malformed frame is dropped, never allowed to kill the feed.
      }
    });

    return () => {
      cancelled = true;
      source.close();
    };
  }, [merge]);

  const nodeStats = useMemo(() => {
    const stats: Record<string, NodeStat> = {};
    for (const event of events) {
      if (!event.source) continue;
      const entry = (stats[event.source] ??= {
        state: "IDLE",
        confidence: null,
        latency: null,
        tokens: 0,
        lastAt: "",
      });
      if (event.type === "NODE_STATE") entry.state = (event.status ?? entry.state).toUpperCase();
      if (event.type === "RISK_CHECK")
        entry.state = (event.status ?? "").toUpperCase() === "REJECTED" ? "VETOED" : "APPROVED";
      if (event.type === "DEBATE_MSG") entry.state = "DEBATING";
      if (event.confidence != null) entry.confidence = event.confidence;
      if (event.latency_ms != null) entry.latency = event.latency_ms;
      if (event.tokens) entry.tokens += event.tokens;
      entry.lastAt = event.timestamp;
    }
    return stats;
  }, [events]);

  const simulate = useCallback(async (symbol: string) => {
    const response = await fetch(`${apiBase()}/api/command-center/simulate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol }),
    });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(detail.slice(0, 200) || `simulate ${response.status}`);
    }
    return (await response.json()) as { run_id: string; task_id: string; mode: string };
  }, []);

  /**
   * Clear this view's frame buffer, so the panels and the counters cover one
   * session instead of every run since the backend started. Touches nothing
   * outside the dashboard: not the database, not the paper trades.
   */
  const resetSession = useCallback(async () => {
    const response = await fetch(`${apiBase()}/api/command-center/reset`, { method: "POST" });
    if (!response.ok) throw new Error(`reset ${response.status}`);
    highestSeq.current = 0;
    setEvents([]);
    await loadBootstrap();
  }, [loadBootstrap]);

  return { bootstrap, events, connection, error, lastAt, nodeStats, simulate, resetSession };
}
