import { cn } from "@/lib/utils";

const DIGITS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];

/** A figure whose digits roll to their new value. Pass it already formatted, e.g. "25,728.55". */
export function RollingNumber({ value, className }: { value: string; className?: string }) {
  const chars = value.split("");
  return (
    <span className={cn("whitespace-nowrap", className)}>
      <span className="sr-only">{value}</span>
      <span aria-hidden>
        {chars.map((c, i) => {
          // Keyed from the right, so units stay units when a digit is added in front.
          const key = chars.length - i;
          if (!/\d/.test(c)) return <span key={`${key}-${c}`}>{c}</span>;
          return (
            <span key={key} className="digit">
              <span style={{ "--d": Number(c), "--i": i } as React.CSSProperties}>
                {DIGITS.map((d) => <span key={d}>{d}</span>)}
              </span>
            </span>
          );
        })}
      </span>
    </span>
  );
}
