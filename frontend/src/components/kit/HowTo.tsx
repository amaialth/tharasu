import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";

/** Instructions for reading a page, closed until wanted so the figures come first. Children are <li>. */
export function HowTo({ children }: { children: ReactNode }) {
  return (
    <details className="group rounded-lg border bg-accent/40">
      <summary className="flex cursor-pointer list-none items-center justify-between px-4 py-2.5 font-medium [&::-webkit-details-marker]:hidden">
        How to use this page
        <ChevronDown className="size-4 text-muted-foreground transition-transform duration-300 ease-out-expo group-open:rotate-180" />
      </summary>
      <ol className="unfold max-w-[80ch] list-inside list-decimal space-y-1.5 px-4 pb-4 text-muted-foreground">{children}</ol>
    </details>
  );
}
