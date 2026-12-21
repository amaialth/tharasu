"use client";

/**
 * Panels 2-6 of the command centre.
 *
 * Every value shown here comes from a frame the run actually emitted, or from
 * the bootstrap payload the backend built from the code that enforces it. Where
 * the app has no such value — an LLM confidence on a deterministic stage, a
 * daily-loss limit on an account with no live orders — the panel says so
 * instead of printing a placeholder that would read as data.
 */

import { useMemo, useState } from "react";
import type { Bootstrap, OpenPosition, SwarmEvent } from "@/lib/commandCenterTypes";
import type { NodeStat } from "@/lib/useSwarmFeed";
import { Empty, Pane, Tag } from "@/components/command-center/Pane";

/** One casing for every status the bus carries, whichever producer wrote it. */
function statusOf(event: SwarmEvent | undefined): string {
  return (event?.status ?? "").toUpperCase();
}

const AMBER = "#F59E0B";
const EMERALD = "#10B981";
const CRIMSON = "#F43F5E";
const CYAN = "#38BDF8";
const VIOLET = "#A855F7";

function clock(iso?: string | null): string {
  if (!iso) return "--:--:--";
  // Frames carry UTC with a Z; the trader's clock is IST.
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--:--:--";
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
    timeZone: "Asia/Kolkata",
  }).format(date);
}

function money(value: number | null | undefined): string {
  if (value == null) return "—";
  const sign = value < 0 ? "-" : "";
  return `${sign}₹${Math.abs(value).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

/* ------------------------------------------------------------------ panel 2 */

export function InspectorPane({
  bootstrap,
  selected,
  nodeStats,
  events,
}: {
  bootstrap: Bootstrap | null;
  selected: string | null;
  nodeStats: Record<string, NodeStat>;
  events: SwarmEvent[];
}) {
  const skill = selected && bootstrap ? bootstrap.skills[selected] : null;
  const stats = selected ? nodeStats[selected] : undefined;

  const raw = useMemo(() => {
    if (!selected) return [];
    return events
      .filter((e) => e.source === selected || e.target === selected)
      .slice(-4)
      .reverse();
  }, [events, selected]);

  return (
    <Pane
      index="02"
      title="Agent Skills & Prompts"
      className="h-full"
      right={
        skill ? (
          <Tag tone={skill.kind === "llm" ? "violet" : "cyan"}>
            {skill.runtime}
          </Tag>
        ) : null
      }
      bodyClassName="grid min-h-0 grid-cols-[190px_1fr]"
    >
      <div className="min-h-0 overflow-y-auto border-r border-[#1E293B] py-1">
        {bootstrap ? (
          Object.entries(bootstrap.skills).map(([id, entry]) => (
            <div
              key={id}
              className={`flex items-center gap-2 px-2 py-1 font-mono text-[11px] ${
                selected === id ? "bg-[#111A29] text-[#E2E8F0]" : "text-[#64748B]"
              }`}
            >
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ background: entry.kind === "llm" ? VIOLET : CYAN }}
              />
              <span className="truncate">{entry.skill ?? `${id} (unmapped)`}</span>
            </div>
          ))
        ) : (
          <Empty>loading skills…</Empty>
        )}
      </div>

      <div className="min-h-0 overflow-y-auto">
        {!skill ? (
          <Empty>
            Select a node in the swarm to read the skill it loads and the prompt
            it runs under.
          </Empty>
        ) : (
          <div className="space-y-3 p-3">
            <div>
              <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
                node
              </div>
              <div className="font-mono text-[11px] text-[#E2E8F0]">{skill.label}</div>
            </div>

            <div>
              <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
                system prompt
              </div>
              <pre className="mt-1 whitespace-pre-wrap rounded-sm border border-[#1E293B] bg-[#080C14] p-2 font-mono text-[11px] leading-relaxed text-[#94A3B8]">
                {skill.prompt}
              </pre>
            </div>

            <div className="grid grid-cols-2 gap-2 font-mono text-[11px]">
              <div>
                <div className="text-[11px] uppercase tracking-[0.16em] text-[#475569]">state</div>
                <div className="text-[#F59E0B]">{stats?.state ?? "IDLE"}</div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-[0.16em] text-[#475569]">latency</div>
                <div className="text-[#CBD5E1]">
                  {stats?.latency != null ? `${stats.latency} ms` : "—"}
                </div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-[0.16em] text-[#475569]">confidence</div>
                <div className="text-[#CBD5E1]">
                  {stats?.confidence != null
                    ? `${Math.round(stats.confidence * 100)}%`
                    : skill.kind === "llm"
                      ? "not reported"
                      : "n/a — deterministic"}
                </div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-[0.16em] text-[#475569]">tokens</div>
                <div className="text-[#CBD5E1]">{stats?.tokens ? stats.tokens : "—"}</div>
              </div>
            </div>

            <div>
              <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
                outputs
              </div>
              <div className="mt-1 flex flex-wrap gap-1">
                {skill.outputs.length ? (
                  skill.outputs.map((out) => (
                    <Tag key={out} tone="cyan">
                      {out}
                    </Tag>
                  ))
                ) : (
                  <span className="font-mono text-[11px] text-[#475569]">none declared</span>
                )}
              </div>
            </div>

            <div>
              <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
                last frames
              </div>
              {raw.length ? (
                <ol className="mt-1 space-y-1">
                  {raw.map((event) => (
                    <li
                      key={event.seq}
                      className="rounded-sm border border-[#1E293B] bg-[#080C14] p-1.5 font-mono text-[11px] leading-relaxed text-[#64748B]"
                    >
                      <span className="text-[#F59E0B]">{clock(event.timestamp)}</span>{" "}
                      <span className="text-[#38BDF8]">{event.type}</span> —{" "}
                      <span className="text-[#94A3B8]">{event.summary || "no summary"}</span>
                    </li>
                  ))}
                </ol>
              ) : (
                <div className="mt-1 font-mono text-[11px] text-[#475569]">
                  nothing yet this session
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </Pane>
  );
}

/* ------------------------------------------------------------------ panel 3 */

const ROSTER_GROUPS: { title: string; ids: string[] }[] = [
  {
    title: "analysts",
    ids: ["market_analyst", "social_analyst", "news_analyst", "fundamentals_analyst"],
  },
  { title: "research debate", ids: ["bull_researcher", "bear_researcher", "research_manager"] },
  { title: "decision", ids: ["trader_decider"] },
  { title: "risk debate", ids: ["aggressive_analyst", "neutral_analyst", "conservative_analyst"] },
  { title: "final", ids: ["portfolio_manager"] },
  {
    title: "deterministic",
    ids: ["market_data", "indicators", "risk_guardrail", "broker_router"],
  },
];

export function RosterPane({
  nodeStats,
  selected,
  onSelect,
}: {
  nodeStats: Record<string, NodeStat>;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <Pane index="03" title="Agent Roster & Confidence" className="h-full" bodyClassName="overflow-y-auto">
      <div className="space-y-2 p-2">
        {ROSTER_GROUPS.map((group) => (
          <div key={group.title}>
            <div className="mb-1 font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
              {group.title}
            </div>
            <div className="space-y-1">
              {group.ids.map((id) => {
                const stat = nodeStats[id];
                const state = stat?.state ?? "IDLE";
                const tone =
                  state === "VETOED" || state === "REJECTED"
                    ? CRIMSON
                    : state === "APPROVED"
                      ? EMERALD
                      : state === "DEBATING"
                        ? VIOLET
                        : state === "ACTIVE"
                          ? AMBER
                          : "#334155";
                const confidence = stat?.confidence ?? null;
                return (
                  <button
                    key={id}
                    onClick={() => onSelect(id)}
                    className={`w-full rounded-sm border px-2 py-1 text-left transition-colors ${
                      selected === id
                        ? "border-[#F59E0B]/60 bg-[#111A29]"
                        : "border-[#1E293B] hover:bg-[#111A29]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[11px] text-[#CBD5E1]">{id}</span>
                      <span className="shrink-0 font-mono text-[11px]" style={{ color: tone }}>
                        {state}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center gap-1.5">
                      <div className="h-1 flex-1 overflow-hidden rounded-full bg-[#1E293B]">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${confidence != null ? Math.round(confidence * 100) : 0}%`,
                            background: AMBER,
                          }}
                        />
                      </div>
                      <span className="w-16 shrink-0 text-right font-mono text-[11px] text-[#64748B]">
                        {confidence != null
                          ? `${Math.round(confidence * 100)}%`
                          : stat?.latency != null
                            ? `${stat.latency}ms`
                            : "—"}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </Pane>
  );
}

/* ------------------------------------------------------------------ panel 4 */

const DEBATE_TYPES = new Set(["DEBATE_MSG", "EDGE_HANDOFF"]);

export function DebatePane({ events }: { events: SwarmEvent[] }) {
  const feed = useMemo(
    () => events.filter((e) => DEBATE_TYPES.has(e.type)).slice(-120).reverse(),
    [events],
  );

  return (
    <Pane
      index="04"
      title="Live Debate & Handoff Stream"
      className="h-full"
      right={<Tag tone="violet">{feed.length} msgs</Tag>}
      bodyClassName="overflow-y-auto"
    >
      {feed.length === 0 ? (
        <Empty>
          No arguments yet. The bull/bear research debate and the risk debate
          appear here as they are spoken — run a Deep Analysis or hit SIMULATE.
        </Empty>
      ) : (
        <ul className="space-y-1 p-2">
          {feed.map((event) => (
            <li key={event.seq} className="font-mono text-[11px] leading-relaxed">
              <span className="text-[#475569]">[{clock(event.timestamp)}]</span>{" "}
              <span style={{ color: event.type === "EDGE_HANDOFF" ? CYAN : VIOLET }}>
                {(event.source ?? "unknown").toUpperCase()}
              </span>
              {event.target ? (
                <>
                  <span className="text-[#475569]"> → </span>
                  <span className="text-[#CBD5E1]">{event.target.toUpperCase()}</span>
                </>
              ) : null}
              <span className="text-[#475569]">:</span>{" "}
              <span className="text-[#94A3B8]">{event.summary || "—"}</span>
            </li>
          ))}
        </ul>
      )}
    </Pane>
  );
}

/* ------------------------------------------------------------------ panel 5 */

export function RiskPane({
  bootstrap,
  events,
}: {
  bootstrap: Bootstrap | null;
  events: SwarmEvent[];
}) {
  const verdicts = useMemo(() => {
    const map: Record<string, SwarmEvent> = {};
    for (const event of events) {
      if (event.type === "RISK_CHECK" && event.check_id) map[event.check_id] = event;
    }
    return map;
  }, [events]);

  const gateChecks = events.filter((e) => e.check_id === "trade_gate").slice(-6).reverse();

  return (
    <Pane
      index="05"
      title="Deterministic Risk Shield"
      className="h-full"
      right={<Tag tone="cyan">no model can override</Tag>}
      bodyClassName="overflow-y-auto"
    >
      <div className="space-y-3 p-2">
        <div className="space-y-1">
          {bootstrap?.risk.rules.map((rule) => {
            const verdict = verdicts[rule.id];
            const state = verdict ? statusOf(verdict) || "PENDING" : "PENDING";
            const colour =
              state === "APPROVED" ? EMERALD : state === "REJECTED" ? CRIMSON : "#64748B";
            const mark = state === "APPROVED" ? "✓" : state === "REJECTED" ? "✗" : "·";
            return (
              <div key={rule.id} className="rounded-sm border border-[#1E293B] px-2 py-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] text-[#CBD5E1]">
                    <span style={{ color: colour }}>[{mark}]</span> {rule.label}
                  </span>
                  <span className="shrink-0 font-mono text-[11px]" style={{ color: colour }}>
                    {state}
                  </span>
                </div>
                <div className="mt-0.5 font-mono text-[11px] text-[#475569]">
                  {rule.limit} · {rule.source}
                </div>
                {verdict?.summary ? (
                  <div className="mt-0.5 font-mono text-[11px] text-[#64748B]">{verdict.summary}</div>
                ) : null}
              </div>
            );
          })}
        </div>

        {bootstrap?.risk.not_applicable.length ? (
          <div>
            <div className="mb-1 font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
              not applicable here
            </div>
            <ul className="space-y-1">
              {bootstrap.risk.not_applicable.map((item) => (
                <li key={item.id} className="font-mono text-[11px] leading-relaxed text-[#475569]">
                  <span className="text-[#64748B]">[–] {item.label}</span> — {item.why}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <div>
          <div className="mb-1 font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
            trade gate verdicts
          </div>
          {gateChecks.length === 0 ? (
            <div className="font-mono text-[11px] text-[#475569]">no picks evaluated yet</div>
          ) : (
            <ul className="space-y-0.5">
              {gateChecks.map((event) => (
                <li key={event.seq} className="font-mono text-[11px] text-[#64748B]">
                  <span style={{ color: statusOf(event) === "REJECTED" ? CRIMSON : EMERALD }}>
                    {statusOf(event) === "REJECTED" ? "✗" : "✓"}
                  </span>{" "}
                  <span className="text-[#94A3B8]">{event.ticker ?? "—"}</span>{" "}
                  {event.summary}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Pane>
  );
}

/* ------------------------------------------------------------------ panel 6 */

export function ConvictionPane({
  events,
  nodeStats,
}: {
  events: SwarmEvent[];
  nodeStats: Record<string, NodeStat>;
}) {
  // The conviction score is the last confidence a node reported. When nothing
  // has reported one, the gauge is empty rather than showing a made-up 0.
  const latest = useMemo(() => {
    const withConfidence = events.filter((e) => e.confidence != null).slice(-1)[0];
    if (withConfidence?.confidence != null) return withConfidence.confidence;
    const any = Object.values(nodeStats).find((s) => s.confidence != null);
    return any?.confidence ?? null;
  }, [events, nodeStats]);

  const score = latest != null ? Math.round(latest * 100) : null;
  const size = 132;
  const radius = 54;
  const circumference = Math.PI * radius; // half circle
  const filled = score != null ? (score / 100) * circumference : 0;

  return (
    <Pane index="06A" title="Signal Conviction" className="h-full">
      <div className="flex h-full flex-col items-center justify-center gap-1">
        <svg width={size} height={size / 1.7} viewBox={`0 0 ${size} ${size / 1.7}`}>
          <path
            d={`M ${size / 2 - radius} ${size / 1.7 - 12} A ${radius} ${radius} 0 0 1 ${size / 2 + radius} ${size / 1.7 - 12}`}
            fill="none"
            stroke="#1E293B"
            strokeWidth="9"
            strokeLinecap="round"
          />
          <path
            d={`M ${size / 2 - radius} ${size / 1.7 - 12} A ${radius} ${radius} 0 0 1 ${size / 2 + radius} ${size / 1.7 - 12}`}
            fill="none"
            stroke={AMBER}
            strokeWidth="9"
            strokeLinecap="round"
            strokeDasharray={`${filled} ${circumference}`}
          />
        </svg>
        <div className="-mt-6 font-mono text-2xl text-[#F59E0B]">
          {score != null ? score : "--"}
          <span className="text-[11px] text-[#475569]"> / 100</span>
        </div>
        <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
          {score != null ? "reported confidence" : "no confidence reported yet"}
        </div>
      </div>
    </Pane>
  );
}

export function PnlPane({ positions }: { positions: OpenPosition[] }) {
  const total = positions.reduce((sum, p) => sum + (p.unrealized_pnl ?? 0), 0);
  // The sparkline keeps the last 60 totals. It used to write a ref during
  // render, which React may skip or repeat; this records each new total once,
  // with the "adjust state while rendering" pattern React documents.
  const [history, setHistory] = useState<number[]>([]);
  const [lastTotal, setLastTotal] = useState<number | null>(null);
  if (total !== lastTotal) {
    setLastTotal(total);
    setHistory((prev) => [...prev, total].slice(-60));
  }

  const max = Math.max(...history.map((v) => Math.abs(v)), 1);
  const points = history
    .map((value, index) => {
      const x = (index / Math.max(history.length - 1, 1)) * 100;
      const y = 30 - (value / max) * 26;
      return `${x},${y}`;
    })
    .join(" ");

  return (
    <Pane index="06B" title="Session P and L" className="h-full">
      <div className="flex h-full flex-col justify-between p-2">
        <div className="flex items-baseline justify-between">
          <div>
            <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-[#475569]">
              open book, net of costs
            </div>
            <div
              className="font-mono text-xl"
              style={{ color: total >= 0 ? EMERALD : CRIMSON }}
            >
              {money(total)}
            </div>
          </div>
          <span className="font-mono text-[11px] text-[#475569]">{positions.length} open</span>
        </div>

        <svg viewBox="0 0 100 34" preserveAspectRatio="none" className="h-10 w-full">
          <polyline points={points} fill="none" stroke={EMERALD} strokeWidth="0.8" />
        </svg>

        <ul className="space-y-0.5">
          {positions.slice(0, 4).map((p) => (
            <li key={p.ticker} className="flex justify-between font-mono text-[11px]">
              <span className="text-[#94A3B8]">{p.ticker}</span>
              <span style={{ color: (p.unrealized_pnl ?? 0) >= 0 ? EMERALD : CRIMSON }}>
                {p.unrealized_pnl_pct != null ? `${p.unrealized_pnl_pct.toFixed(2)}%` : "—"}
              </span>
            </li>
          ))}
          {positions.length === 0 ? (
            <li className="font-mono text-[11px] text-[#475569]">no open paper trades</li>
          ) : null}
        </ul>
      </div>
    </Pane>
  );
}

export function OrdersPane({ events }: { events: SwarmEvent[] }) {
  const orders = useMemo(
    () => events.filter((e) => e.type === "ORDER_EVENT").slice(-40).reverse(),
    [events],
  );

  return (
    <Pane
      index="06C"
      title="Execution & Audit Log"
      className="h-full"
      right={<Tag tone="emerald">PAPER</Tag>}
      bodyClassName="overflow-hidden"
    >
      {orders.length === 0 ? (
        <Empty>
          No order has been routed this session. This app has no live order path —
          every row here would read PAPER.
        </Empty>
      ) : (
        <div className="h-full overflow-y-auto">
          <table className="w-full font-mono text-[11px]">
            <thead className="sticky top-0 bg-[#0C111C] text-[#475569]">
              <tr className="text-left uppercase tracking-wider">
                <th className="px-2 py-1 font-normal">time</th>
                <th className="px-2 py-1 font-normal">symbol</th>
                <th className="px-2 py-1 font-normal">mode</th>
                <th className="px-2 py-1 font-normal">status</th>
                <th className="px-2 py-1 font-normal">detail</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((event) => (
                <tr key={event.seq} className="border-t border-[#1E293B] text-[#94A3B8]">
                  <td className="px-2 py-0.5 text-[#64748B]">{clock(event.timestamp)}</td>
                  <td className="px-2 py-0.5 text-[#CBD5E1]">{event.ticker ?? "—"}</td>
                  <td className="px-2 py-0.5" style={{ color: CYAN }}>
                    {event.mode}
                  </td>
                  <td className="px-2 py-0.5" style={{ color: EMERALD }}>
                    {event.status ?? "—"}
                  </td>
                  <td className="px-2 py-0.5">{event.summary ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Pane>
  );
}
