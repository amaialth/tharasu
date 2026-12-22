/** What GET /api/intraday/terminal and /positions send (backend/terminal.py, backend/routers/intraday.py). */
export type Stats = {
  closed: number; wins: number; win_rate: number | null; net_pnl: number; avg_win: number | null; avg_loss: number | null;
  profit_factor: number | null; max_drawdown: number; days: number; equity: number[] | null;
};
export type MonteCarlo = {
  paths: number; trades: number; p5: number[]; p25: number[]; p50: number[]; p75: number[]; p95: number[]; realised: number[];
  p_positive: number; hist?: { lo: number; width: number; counts: number[] }; p_value?: number;
};
export type Book = { bids: [number, number][]; asks: [number, number][]; ts: number | null; spread: number; imbalance: number | null; micro: number | null };
export type Order = {
  id: number; ts: string; book: string; kind: string; broker: string; symbol: string; side: string; qty: number;
  status: string; reason: string | null; sandbox: string | null; answer_ms: number | null;
};
export type Trade = {
  id: string; book: string; instrument: string; side: string; units: number; setup: string | null; status: string;
  entry_ts: string; entry: number | null; exit_ts: string | null; exit: number | null; stop: number | null; target: number | null;
  or_high: number | null; or_low: number | null; reason: string | null; pnl: number | null; r: number | null;
};
export type LogItem = { ts: string; kind: "entry" | "exit" | "order" | "alert"; text: string };
export type Inst = {
  id: string; phase: string | null; hi: number | null; lo: number | null; stop: number | null; target: number | null;
  last?: number | null; signal?: string | null;
};
export type Strategy = { name: string; kind: string; instruments: Inst[] };
export type Feed = {
  connected: boolean; rate?: number; age?: number | null; last_tick?: number | null; provider?: string; source?: string;
  poll_interval?: number | null; last_error?: string | null;
};
export type TerminalData = {
  generated: number; stats: Stats; by_book: Record<string, Stats>; montecarlo: MonteCarlo | null; books?: Record<string, Book>;
  trades?: Trade[]; orders: Order[]; log: LogItem[];
  node: { running: boolean; feed: Feed | null; strategies: Strategy[]; instruments_loaded: number | null };
  execution: { modes: Record<string, string>; realised_today: number } | null;
};
export type Position = {
  id: string; book: string; instrument: string; side: "LONG" | "SHORT"; units: number; entry: number; mark: number | null;
  stop: number | null; target: number | null; unrealized: number | null; entry_ts: string | null;
};
export type Positions = { live: boolean; positions: Position[]; unrealized_total: number; realised_total: number };
export type BookFilter = "all" | "futures" | "equity" | "options";
export type Point = { t: number; p: number };

const NAMES: Record<string, string> = {
  IndexFutORB: "Index futures breakout", IndexFutPdhFail: "Index failed breakout", IndexFutRetest: "Index range retest",
  EquityIntradayORB: "Stock breakout", GapStrategy: "Gap", TrendCrossStrategy: "Trend cross", TrendStrategy: "Trend",
  VwapPullbackStrategy: "VWAP pullback", StocksInPlay: "Stock volume breakout", IndexOptionsORB: "Options breakout",
  OptionsOR30: "Options 09:45 breakout", OptionsNoise: "Options momentum", MarketHedge: "Market hedge", OptionProtect: "Options protection",
};
export const strategyName = (s: string) => NAMES[s] ?? s;
export const strategyBook = (s: string): BookFilter => (/^(IndexFut|MarketHedge)/.test(s) ? "futures" : /^(IndexOptions|Option)/.test(s) ? "options" : "equity");
export const shortName = (id: string) => id.replace(/\.(NSE|NFO)$/, "");
export const isShort = (side: string) => /^(short|sell)$/i.test(side);

export const price = (n: number | null | undefined) =>
  n == null ? "-" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const rupees = (n: number | null | undefined, sign = false) =>
  n == null ? "-" : `${n < 0 ? "\u2212" : sign && n > 0 ? "+" : ""}₹${Math.abs(Math.round(n)).toLocaleString("en-IN")}`;
export const pnlTone = (n: number | null | undefined) => (n == null || Math.round(n) === 0 ? "" : n > 0 ? "text-gain" : "text-loss");
