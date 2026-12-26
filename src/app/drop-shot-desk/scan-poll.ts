const minute = 60_000;
export const SCAN_INTERVAL_MS = 15 * minute;
// A scan's odds are usually saved within about 20 seconds of its observed time.
const SAVE_DELAY_MS = 20_000;
const LATE_WINDOW_MS = 10 * minute;

/** When the open page should next ask whether a newer scan has been saved. */
export function nextScanCheck(now: number, latestScan: number): number {
  if (!latestScan) return now + minute;
  const due = latestScan + SCAN_INTERVAL_MS + SAVE_DELAY_MS;
  if (now < due) return due;
  // Once due, ask every minute so a late scan still appears within a minute.
  // If scans have stopped, ask every five minutes instead.
  return now + (now - due < LATE_WINDOW_MS ? minute : 5 * minute);
}
