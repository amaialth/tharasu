"use client";

import { Suspense, useEffect, useRef, type ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { InHub } from "@/components/layout/PageTitle";

export type HubTab = { id: string; label: string; content: ReactNode };

function Inner({ title, subtitle, tabs }: { title: string; subtitle?: string; tabs: HubTab[] }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const current = tabs.find((t) => t.id === params.get("tab"))?.id ?? tabs[0].id;
  const strip = useRef<HTMLDivElement>(null);

  // On a narrow screen the open tab may be outside the scrolled strip.
  useEffect(() => {
    strip.current?.querySelector("[data-active]")?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [current]);

  return (
    <div>
      <div className="flex flex-wrap items-baseline gap-x-4 px-4 pt-5 md:px-6">
        <h1 className="text-3xl font-bold">{title}</h1>
        {subtitle && <p className="text-muted-foreground">{subtitle}</p>}
      </div>
      <Tabs value={current} onValueChange={(v) => router.replace(`${pathname}?tab=${v}`, { scroll: false })} className="gap-0">
        <div ref={strip} className="scroll-edge overflow-x-auto border-b px-4 md:px-6">
          <TabsList variant="line">
            {tabs.map((t) => (
              <TabsTrigger key={t.id} value={t.id}>{t.label}</TabsTrigger>
            ))}
          </TabsList>
        </div>
        <InHub.Provider value={true}>
          {tabs.map((t) => (
            <TabsContent key={t.id} value={t.id}>
              {t.id === current ? <div className="page-in">{t.content}</div> : null}
            </TabsContent>
          ))}
        </InHub.Provider>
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
