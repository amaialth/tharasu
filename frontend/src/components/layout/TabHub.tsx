"use client";

import { Suspense, type ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export type HubTab = { id: string; label: string; content: ReactNode };

function Inner({ title, subtitle, tabs }: { title: string; subtitle?: string; tabs: HubTab[] }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const current = tabs.find((t) => t.id === params.get("tab"))?.id ?? tabs[0].id;
  return (
    <div className="space-y-3">
      <div className="px-6 pt-6">
        <h1 className="text-2xl font-bold">{title}</h1>
        {subtitle && <p className="text-sm text-muted-foreground mt-1">{subtitle}</p>}
      </div>
      <Tabs value={current} onValueChange={(v) => router.replace(`${pathname}?tab=${v}`, { scroll: false })}>
        <div className="px-6 overflow-x-auto">
          <TabsList>
            {tabs.map((t) => (
              <TabsTrigger key={t.id} value={t.id}>{t.label}</TabsTrigger>
            ))}
          </TabsList>
        </div>
        {tabs.map((t) => (
          <TabsContent key={t.id} value={t.id}>
            {t.id === current ? t.content : null}
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}

/** One page, several tabs. The tab lives in the URL (?tab=...), so links and the back button work. Only the open tab is rendered. */
export function TabHub(props: { title: string; subtitle?: string; tabs: HubTab[] }) {
  return (
    <Suspense fallback={<div className="p-6 text-muted-foreground">Loading...</div>}>
      <Inner {...props} />
    </Suspense>
  );
}
