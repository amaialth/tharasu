/** Win rate against the 50% line. */
export function WinBar({ value, index = 0 }: { value: number; index?: number }) {
  return (
    <span className="flex items-center gap-3">
      <span className="relative h-2 w-full max-w-52 min-w-20 rounded-[2px] bg-muted">
        <span className="grow-x absolute inset-y-0 left-0 origin-left rounded-[2px] bg-primary" style={{ width: `${Math.min(100, value)}%`, "--i": index } as React.CSSProperties} />
        <span className="absolute -inset-y-1 left-1/2 w-0.5 bg-foreground" />
      </span>
      <span className="w-12">{value}%</span>
    </span>
  );
}
