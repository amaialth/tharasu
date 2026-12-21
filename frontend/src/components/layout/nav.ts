import {
  Activity, Award, FlaskConical, Home, PieChart, Search, Settings, Sparkles, type LucideIcon,
} from "lucide-react";

export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Older addresses that show the same content, so the right item stays lit. */
  also?: string[];
  tabs?: { id: string; label: string; words?: string }[];
};

export const NAV: NavItem[] = [
  { href: "/", label: "Today", icon: Home },
  {
    href: "/discover", label: "Discover", icon: Sparkles, also: ["/recommendations", "/scanner", "/strategies", "/news"],
    tabs: [{ id: "picks", label: "Top picks", words: "recommendations buy sell" }, { id: "scan", label: "Market scan", words: "gap volume breakout" }, { id: "strategies", label: "Strategies", words: "support resistance cyclical pivot" }, { id: "news", label: "News" }],
  },
  {
    href: "/analyze", label: "Analyze", icon: Search, also: ["/analysis", "/charts"],
    tabs: [{ id: "deep", label: "Deep analysis", words: "ai agents" }, { id: "charts", label: "Charts", words: "candlestick" }],
  },
  {
    href: "/portfolio", label: "Portfolio", icon: PieChart, also: ["/equity-portfolio-analysis", "/history"],
    tabs: [{ id: "holdings", label: "Holdings review", words: "kite positions" }, { id: "trades", label: "My trades", words: "history p&l log" }],
  },
  {
    href: "/paper", label: "Paper trading", icon: FlaskConical, also: ["/simulation", "/backtest"],
    tabs: [{ id: "book", label: "Stock book", words: "simulation" }, { id: "intraday", label: "Intraday", words: "futures equity options" }, { id: "pnl", label: "P&L heat map" }, { id: "swing", label: "Swing paper test" }, { id: "backtests", label: "Strategy backtests" }, { id: "ai", label: "AI backtest" }],
  },
  {
    href: "/scorecard", label: "Scorecard", icon: Award, also: ["/performance", "/signals", "/verdict-calibration", "/confidence-calibration", "/shadow-trades", "/insights"],
    tabs: [{ id: "strategies", label: "Strategy performance", words: "win rate" }, { id: "signals", label: "Signals", words: "weights" }, { id: "verdicts", label: "Verdict calibration", words: "risk" }, { id: "confidence", label: "Confidence calibration", words: "brier" }, { id: "shadow", label: "Shadow trades", words: "skipped" }, { id: "insights", label: "Learning insights" }],
  },
  {
    href: "/agents", label: "Agents", icon: Activity, also: ["/command-center", "/memory-admin"],
    tabs: [{ id: "pipeline", label: "Live pipeline" }, { id: "mission", label: "Mission control", words: "watcher swarm" }, { id: "memory", label: "Memory", words: "lessons" }],
  },
  { href: "/settings", label: "Settings", icon: Settings },
];

export const isCurrent = (item: NavItem, pathname: string) =>
  item.href === "/" ? pathname === "/" : [item.href, ...(item.also ?? [])].some((h) => pathname === h || pathname.startsWith(`${h}/`));
