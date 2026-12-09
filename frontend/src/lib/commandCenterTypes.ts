/** Shared types for the Mission Control command centre. */

export type SwarmEventType =
  | "EDGE_HANDOFF"
  | "NODE_STATE"
  | "DEBATE_MSG"
  | "RISK_CHECK"
  | "ORDER_EVENT"
  | "RUN_STATE";

export type NodeKind = "deterministic" | "llm" | "unknown";

export interface SwarmEvent {
  seq: number;
  type: SwarmEventType;
  mode: "PAPER";
  timestamp: string;
  run_id?: string;
  ticker?: string;
  source?: string;
  target?: string | null;
  node_kind?: NodeKind;
  status?: string;
  confidence?: number | null;
  latency_ms?: number | null;
  tokens?: number | null;
  cost_usd?: number | null;
  check_id?: string;
  summary?: string;
  detail_payload?: Record<string, unknown>;
}

export interface TopologyNode {
  id: string;
  label: string;
  kind: "deterministic" | "llm";
}

export interface TopologyEdge {
  source: string;
  target: string;
  kind: string;
}

export interface SkillEntry {
  label: string;
  kind: "deterministic" | "llm";
  runtime: string;
  skill: string | null;
  prompt: string;
  outputs: string[];
}

export interface RiskRule {
  id: string;
  label: string;
  limit: string;
  source: string;
  enforced: boolean;
}

export interface NotApplicable {
  id: string;
  label: string;
  why: string;
}

export interface OpenPosition {
  ticker: string;
  entry_price: number | null;
  current_price: number | null;
  unrealized_pnl: number | null;
  unrealized_pnl_pct: number | null;
  current_price_time: string | null;
}

export interface Bootstrap {
  generated_at: string;
  system: { name: string; title: string; version: string };
  environments: { id: string; label: string; active: boolean; note: string }[];
  mode: "PAPER";
  topology: { mode: string; nodes: TopologyNode[]; edges: TopologyEdge[] };
  skills: Record<string, SkillEntry>;
  risk: { rules: RiskRule[]; not_applicable: NotApplicable[] };
  runs: {
    run_id: string;
    started: string | null;
    events: number | null;
    mode: string;
    summary: string | null;
  }[];
  events: SwarmEvent[];
  session: {
    /** null when no run reported usage: the graph has no token accounting. */
    tokens: number | null;
    cost_usd: number | null;
    measured: boolean;
    runs: number;
  };
  open_positions: OpenPosition[];
}
