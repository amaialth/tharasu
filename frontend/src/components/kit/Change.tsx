import { cn } from "@/lib/utils";

const TONE = { up: "text-gain", down: "text-loss", flat: "text-muted-foreground" };

/** Signed figure in the gain, loss or neutral colour. Zero is neutral, not green. */
export function Change({ value, digits = 2, suffix = "%", className }: { value: number | null | undefined; digits?: number; suffix?: string; className?: string }) {
  if (value == null || Number.isNaN(value)) return <span className="text-muted-foreground">-</span>;
  const rounded = Number(value.toFixed(digits));
  const tone = rounded > 0 ? "up" : rounded < 0 ? "down" : "flat";
  const text = Math.abs(rounded).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return <span className={cn(TONE[tone], className)}>{rounded > 0 ? "+" : rounded < 0 ? "\u2212" : ""}{text}{suffix}</span>;
}
