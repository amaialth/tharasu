/** Shared semantic color tokens with light + dark variants */

export const statusColors = {
  surfaceInset: "bg-white/60 dark:bg-card/60",
  surfacePanel: "!bg-white dark:!bg-card",
  surfaceInsetLight: "bg-white/40 dark:bg-card/40",
  neutral: "!bg-muted text-muted-foreground border-border dark:!bg-muted dark:text-muted-foreground dark:border-border",
  bullish: "!bg-green-500/10 text-gain border-green-500/30",
  bearish: "!bg-red-500/10 text-loss border-red-500/30",
  caution: "!bg-yellow-500/10 text-caution border-yellow-500/30",
  info: "!bg-blue-500/10 text-primary border-blue-500/30",
  purple: "!bg-purple-500/10 text-primary border-purple-500/30",
  orange: "!bg-orange-500/10 text-caution border-orange-500/30",
  amber: "!bg-amber-500/10 text-caution border-amber-500/30",
  teal: "!bg-teal-500/10 text-primary border-teal-500/30",
  indigo: "!bg-indigo-500/10 text-primary border-indigo-500/30",
} as const;

export type StatusColorKey = keyof typeof statusColors;

/** Split a combined token into bg, text, and border classes */
export function splitStatusColor(token: string): { bg: string; text: string; border: string } {
  const parts = token.split(" ");
  return {
    bg: parts.filter((p) => p.includes("bg-")).join(" "),
    text: parts.filter((p) => p.startsWith("text-") || p.includes(":text-")).join(" "),
    border: parts.filter((p) => p.startsWith("border-") || p.includes(":border-")).join(" "),
  };
}

export function pnlPanel(positive: boolean): string {
  return positive ? statusColors.bullish : statusColors.bearish;
}

export function pnlText(positive: boolean): string {
  return positive
    ? "text-gain"
    : "text-loss";
}

export function iconBadge(color: StatusColorKey): string {
  const map: Record<StatusColorKey, string> = {
    surfaceInset: "text-muted-foreground bg-muted",
    surfacePanel: "text-foreground bg-card",
    surfaceInsetLight: "text-muted-foreground bg-muted/50",
    neutral: "text-muted-foreground bg-muted dark:text-muted-foreground dark:bg-muted",
    bullish: "text-gain bg-green-500/10",
    bearish: "text-loss bg-red-500/10",
    caution: "text-caution bg-yellow-500/10",
    info: "text-primary bg-blue-500/10",
    purple: "text-primary bg-purple-500/10",
    orange: "text-caution bg-orange-500/10",
    amber: "text-caution bg-amber-500/10",
    teal: "text-primary bg-teal-500/10",
    indigo: "text-primary bg-indigo-500/10",
  };
  return map[color];
}

export function cautionSubtle(): string {
  return "border-yellow-500/30 !bg-yellow-500/10";
}

export function infoSubtle(): string {
  return "border-blue-500/30 bg-blue-500/10";
}

export function infoBorder(): string {
  return "border-blue-500/30";
}

export function sectorHeatmapColor(returnPct: number): { bg: string; text: string; border: string } {
  if (returnPct >= 8) return { bg: "bg-green-500", text: "text-white", border: "border-green-600" };
  if (returnPct >= 5) return { bg: "bg-green-400", text: "text-white", border: "border-green-500" };
  if (returnPct >= 2) return { bg: "bg-green-500/30", text: "text-gain", border: "border-green-500/30" };
  if (returnPct >= 0) return splitStatusColor(statusColors.bullish);
  if (returnPct >= -2) return splitStatusColor(statusColors.bearish);
  if (returnPct >= -5) return { bg: "bg-red-500/30", text: "text-loss", border: "border-red-500/30" };
  if (returnPct >= -8) return { bg: "bg-red-400", text: "text-white", border: "border-red-500" };
  return { bg: "bg-red-500", text: "text-white", border: "border-red-600" };
}

export function confidenceBadge(probability: number): string {
  if (probability >= 70) return "bg-green-500/10 text-gain border-green-500/30";
  if (probability >= 60) return splitStatusColor(statusColors.caution).bg + " " + splitStatusColor(statusColors.caution).text + " " + splitStatusColor(statusColors.caution).border;
  return splitStatusColor(statusColors.neutral).bg + " " + splitStatusColor(statusColors.neutral).text + " " + splitStatusColor(statusColors.neutral).border;
}

export function directionBg(direction: string): string {
  const d = String(direction || "").toUpperCase();
  if (d === "BULLISH" || d === "BUY" || d === "LONG") return "text-gain bg-green-500/10";
  if (d === "BEARISH" || d === "SELL" || d === "SHORT") return "text-loss bg-red-500/10";
  return "text-muted-foreground bg-muted dark:text-muted-foreground dark:bg-muted";
}
