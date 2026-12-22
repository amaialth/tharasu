import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { RollingNumber } from "@/components/kit/RollingNumber";

export type Stat = { label: string; value: string; note?: ReactNode; tone?: "gain" | "loss" };

/** Headline figures in one row, set in the narrow width so they can be large without needing a card each. */
export function StatStrip({ stats, className }: { stats: Stat[]; className?: string }) {
  return (
    <dl className={cn("flex flex-wrap gap-x-10 gap-y-4 rounded-lg border bg-card px-5 py-4", className)}>
      {stats.map((s) => (
        <div key={s.label}>
          <dt className="text-sm text-muted-foreground">{s.label}</dt>
          <dd className={cn("text-4xl leading-tight font-extrabold font-stretch-[78%]", s.tone === "gain" && "text-gain", s.tone === "loss" && "text-loss")}>
            <RollingNumber value={s.value} />
          </dd>
          {s.note && <dd className="text-sm text-muted-foreground">{s.note}</dd>}
        </div>
      ))}
    </dl>
  );
}
