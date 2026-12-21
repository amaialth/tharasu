import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A titled surface. Tables run edge to edge inside it; use PanelBody for anything that needs padding. */
export function Panel({ title, aside, children, className }: { title: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("min-w-0 overflow-hidden rounded-lg border bg-card", className)}>
      <header className="flex min-h-12 flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2">
        <h2 className="font-semibold font-stretch-[106%]">{title}</h2>
        {aside && <div className="ml-auto flex items-center gap-2 text-sm text-muted-foreground">{aside}</div>}
      </header>
      {children}
    </section>
  );
}

export function PanelBody({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("px-4 pb-4", className)}>{children}</div>;
}

/** Closing line under a panel's content. */
export function PanelNote({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("border-t px-4 py-2.5 text-sm text-muted-foreground", className)}>{children}</div>;
}

export function SkeletonRows({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("space-y-2 px-4 pb-4", className)} role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => <div key={i} className="h-7 animate-pulse rounded bg-muted" style={{ animationDelay: `${i * 90}ms` }} />)}
    </div>
  );
}
