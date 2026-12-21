"use client";

import { createContext, useContext, type ReactNode } from "react";

/** True inside a hub (TabHub), which already prints the page's title. */
export const InHub = createContext(false);

/** A page's own title. A page shown as a hub tab leaves it out, so there is one title per screen. */
export function PageTitle({ children }: { children: ReactNode }) {
  if (useContext(InHub)) return null;
  return <h1 className="text-2xl font-bold">{children}</h1>;
}
