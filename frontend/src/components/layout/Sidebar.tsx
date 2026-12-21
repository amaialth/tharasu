"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LogOut } from "lucide-react";
import { toast } from "sonner";
import { ThemeToggle } from "@/components/theme/ThemeToggle";
import { NAV, isCurrent } from "@/components/layout/nav";
import { APP_NAME, APP_TAGLINE } from "@/lib/brand";
import { logout } from "@/lib/api";
import { cn } from "@/lib/utils";

/** The menu itself, shared by the desktop rail and the phone's slide-over panel. */
export function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const at = NAV.findIndex((item) => isCurrent(item, pathname));

  const signOut = async () => {
    try {
      await logout();
      router.replace("/login");
      router.refresh();
    } catch {
      toast.error("Unable to sign out. Please try again.");
    }
  };

  return (
    <div className="flex h-full flex-col bg-rail px-2.5 py-4 text-rail-foreground">
      <Link href="/" onClick={onNavigate} className="mb-5 block px-2.5 text-white">
        <span className="block text-[1.7rem] leading-none font-extrabold font-stretch-[125%]">{APP_NAME}</span>
        <span className="mt-1.5 block text-xs text-rail-foreground">{APP_TAGLINE}</span>
      </Link>

      <nav aria-label="Main" className="relative">
        {/* One marker that slides between items, rather than a background on each. */}
        <span
          aria-hidden
          className={cn("absolute inset-x-0 top-0 h-10 rounded-md bg-rail-active transition-[translate,opacity] duration-400 ease-out-expo", at < 0 && "opacity-0")}
          style={{ translate: `0 ${Math.max(at, 0) * 42}px` }}
        />
        <ul className="relative space-y-0.5">
          {NAV.map((item, i) => (
            <li key={item.href}>
              <Link
                href={item.href}
                onClick={onNavigate}
                aria-current={i === at ? "page" : undefined}
                className={cn(
                  "flex h-10 items-center gap-2.5 rounded-md px-2.5 transition-[color,font-stretch] duration-300 ease-out-expo hover:text-white hover:font-stretch-[108%]",
                  i === at && "font-semibold text-white font-stretch-[108%]"
                )}
              >
                <item.icon className="size-4 shrink-0" aria-hidden />
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>

      <div className="mt-auto space-y-2 pt-6">
        <ThemeToggle onRail />
        <button type="button" onClick={signOut} className="flex h-9 w-full items-center gap-2.5 rounded-md px-2.5 text-sm hover:text-white">
          <LogOut className="size-4" aria-hidden /> Sign out
        </button>
      </div>
    </div>
  );
}

export function Sidebar() {
  return (
    <aside className="sticky top-0 hidden h-dvh w-47 shrink-0 overflow-y-auto bg-rail lg:block">
      <SidebarContent />
    </aside>
  );
}
