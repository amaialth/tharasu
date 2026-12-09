"use client";

import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

/**
 * False during server rendering and the first client render, true after mount.
 *
 * For values that can only be known in the browser (the visitor's clock, the
 * local timezone): render nothing until mounted so the server HTML and the
 * first client render match, and React does not report a hydration mismatch.
 * Uses useSyncExternalStore because it gives React the two snapshots it wants
 * for exactly this case — there is no setState in an effect.
 */
export function useIsMounted(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true, // client snapshot
    () => false, // server snapshot
  );
}
