"use client";

import { useSyncExternalStore } from "react";

const everySecond = (tick: () => void) => {
  const id = setInterval(tick, 1000);
  return () => clearInterval(id);
};

/** The current time, updated every second. Null on the server and the first render, which have no clock to agree on. */
export function useNow(): Date | null {
  const second = useSyncExternalStore(everySecond, () => Math.floor(Date.now() / 1000), () => 0);
  return second ? new Date(second * 1000) : null;
}
