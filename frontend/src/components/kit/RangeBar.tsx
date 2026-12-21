import { cn } from "@/lib/utils";

/** Where a price sits between two levels. The same drawing as the day's risk gauge. */
export function RangeBar({ low, value, high, lowLabel, highLabel, className }: { low: number; value: number; high: number; lowLabel: string; highLabel: string; className?: string }) {
  const at = high > low ? Math.min(100, Math.max(0, ((value - low) / (high - low)) * 100)) : 50;
  const n = (v: number) => v.toLocaleString("en-IN", { maximumFractionDigits: 0 });
  return (
    <div
      role="img"
      aria-label={`${lowLabel} ${n(low)}, price ${n(value)}, ${highLabel} ${n(high)}`}
      className={cn("grid grid-cols-[3.2em_1fr_3.2em] items-center gap-1.5 font-stretch-[84%] text-xs text-muted-foreground", className)}
    >
      <span className="text-right">{n(low)}</span>
      <span className="relative h-1 min-w-16 rounded-full bg-border">
        <span className="absolute inset-0 transition-transform duration-700 ease-out-expo starting:-translate-x-1/2" style={{ transform: `translateX(${at}%)` }}>
          <span className="absolute -top-1 -left-0.5 h-3 w-1 rounded-full bg-foreground" />
        </span>
      </span>
      <span>{n(high)}</span>
    </div>
  );
}
