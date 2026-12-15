// India Standard Time helpers.
//
// The market runs on IST, but the browser runs on whatever zone the machine is
// set to. Reading the clock with getHours() or formatting with
// toLocaleTimeString() without a zone shows the visitor's local time: from New
// York at 11:37 PM the dashboard said "Market closed" while NSE had been open
// for an hour. Market times go through these helpers instead.

export const IST_TZ = "Asia/Kolkata";

const NAIVE_TS = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

/** Parse a backend timestamp. The backend writes naive timestamps in UTC
 * (SQLite's datetime('now'), Nautilus entry times), so a string with no zone
 * is read as UTC rather than as the browser's local time. */
export function parseUtc(ts: string | number | Date): Date {
  if (ts instanceof Date) return ts;
  if (typeof ts === "number") return new Date(ts);
  const s = ts.trim();
  if (NAIVE_TS.test(s)) return new Date(`${s.replace(" ", "T")}Z`);
  return new Date(s);
}

const WEEKDAYS: Record<string, number> = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };

/** Hour (0-23), minute and weekday (0 = Sunday) on the IST clock. */
export function istClock(now: Date): { hour: number; minute: number; weekday: number } {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: IST_TZ,
    hour: "2-digit",
    minute: "2-digit",
    weekday: "short",
    hourCycle: "h23",
  }).formatToParts(now);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return { hour: Number(get("hour")), minute: Number(get("minute")), weekday: WEEKDAYS[get("weekday")] ?? 0 };
}

function format(ts: string | number | Date | null | undefined, options: Intl.DateTimeFormatOptions): string {
  if (ts == null || ts === "") return "-";
  const date = parseUtc(ts);
  if (Number.isNaN(date.getTime())) return String(ts);
  return new Intl.DateTimeFormat("en-IN", { timeZone: IST_TZ, ...options }).format(date);
}

/** "10:07 am" (or "10:07:16 am") in IST. */
export function formatIstTime(ts: string | number | Date | null | undefined, opts: { seconds?: boolean } = {}): string {
  return format(ts, { hour: "2-digit", minute: "2-digit", ...(opts.seconds ? { second: "2-digit" } : {}) });
}

/** "15 Dec, 10:07 am" in IST. */
export function formatIstDateTime(ts: string | number | Date | null | undefined): string {
  return format(ts, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** "15 Dec 2026" in IST. */
export function formatIstDate(ts: string | number | Date | null | undefined): string {
  return format(ts, { day: "numeric", month: "short", year: "numeric" });
}
