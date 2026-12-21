"use client";

import { memo } from "react";

/** Memoized shell so theme toggles don't re-render the full page tree. */
export const MainContent = memo(function MainContent({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <main className="min-w-0 flex-1 ml-64 min-h-screen bg-background">{children}</main>
  );
});
