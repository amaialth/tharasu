"use client";

import { type MouseEvent } from "react";
import { flushSync } from "react-dom";
import { useTheme } from "next-themes";
import { Sun, Moon, Monitor } from "lucide-react";
import { cn } from "@/lib/utils";
import { useIsMounted } from "@/lib/useIsMounted";
import { withoutThemeTransitions } from "@/lib/disable-theme-transitions";

const options = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
] as const;

/** Light, dark or system. The new theme opens in a circle from the button that chose it. */
export function ThemeToggle({ onRail = false }: { onRail?: boolean }) {
  const { theme, setTheme } = useTheme();
  const mounted = useIsMounted();

  const choose = (value: string, event: MouseEvent<HTMLButtonElement>) => {
    if (value === theme) return;
    const apply = () => withoutThemeTransitions(() => flushSync(() => setTheme(value)));
    if (!document.startViewTransition || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      apply();
      return;
    }
    const r = event.currentTarget.getBoundingClientRect();
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    document.startViewTransition(apply).ready.then(() => {
      document.documentElement.animate(
        { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
        { duration: 520, easing: "cubic-bezier(0.16, 1, 0.3, 1)", pseudoElement: "::view-transition-new(root)" },
      );
    }).catch(() => {});
  };

  return (
    <div role="group" aria-label="Theme" className={cn("grid max-w-xs grid-cols-3 gap-0.5 rounded-md p-0.5", onRail ? "bg-black/20" : "bg-muted")}>
      {options.map(({ value, label, icon: Icon }) => {
        const active = mounted && theme === value;
        return (
          <button
            key={value}
            type="button"
            aria-pressed={active}
            aria-label={`${label} theme`}
            title={label}
            onClick={(e) => choose(value, e)}
            className={cn(
              "flex h-8 items-center justify-center gap-2 rounded-[5px] text-sm transition-colors",
              onRail ? "hover:text-white" : "text-muted-foreground hover:text-foreground",
              active && (onRail ? "bg-rail-active text-white" : "bg-card font-semibold text-foreground shadow-sm dark:bg-accent"),
            )}
          >
            <Icon className="size-4" aria-hidden />
            {!onRail && label}
          </button>
        );
      })}
    </div>
  );
}
