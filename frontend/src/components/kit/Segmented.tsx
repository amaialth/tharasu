"use client";

import { cn } from "@/lib/utils";

/** A small set of choices with a thumb that slides to the chosen one. */
export function Segmented<T extends string | number>({ label, options, value, onChange, disabled }: {
  label: string;
  options: { value: T; label: React.ReactNode }[];
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
}) {
  const at = Math.max(0, options.findIndex((o) => o.value === value));
  return (
    <div role="group" aria-label={label} className="relative inline-grid auto-cols-fr grid-flow-col rounded-md bg-muted p-0.5 text-sm">
      <span
        aria-hidden
        className="absolute inset-y-0.5 left-0.5 rounded-[5px] bg-card shadow-sm transition-transform duration-300 ease-out-expo dark:bg-accent"
        style={{ width: `calc((100% - 4px) / ${options.length})`, transform: `translateX(${at * 100}%)` }}
      />
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          aria-pressed={o.value === value}
          disabled={disabled}
          onClick={() => onChange(o.value)}
          className={cn("relative rounded-[5px] px-3 py-1 whitespace-nowrap transition-colors", o.value === value ? "font-semibold text-foreground" : "text-muted-foreground hover:text-foreground")}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
