// Keeps the opened snapshot in this server's memory until the collector has
// written a newer one. The page, the list refresh and the graph clicks share it.
export type Opener<T> = (atLeast?: number) => Promise<T | null>;

export function createOpener<T>({
  mark,
  open,
  scanOf,
  clock = Date.now,
  trust = 10_000,
}: {
  // A cheap label of the stored file that changes with every write, or null
  // when it cannot be read. Null means: open the file again.
  mark: () => Promise<string | null>;
  open: () => Promise<T | null>;
  // The collector's scan time of an opened file.
  scanOf: (value: T) => number;
  clock?: () => number;
  // How long an answer stands before the store is asked again, in ms.
  trust?: number;
}): Opener<T> {
  let held: { value: T; scan: number; mark: string | null; at: number } | null = null;
  let busy: Promise<T | null> | null = null;

  async function look(): Promise<T | null> {
    const seen = await mark().catch(() => null);
    // Still correct without a label, but every look then downloads the file.
    if (seen == null) console.warn("Odds drop desk: storage gave no label for the file.");
    if (held && seen != null && seen === held.mark) {
      held.at = clock();
      return held.value;
    }
    const value = await open();
    if (value == null) return null;
    const scan = scanOf(value);
    // A read that raced the collector can return the older file under the new
    // label. Without the label the next request opens the file again.
    held = { value, scan, mark: held && scan <= held.scan ? null : seen, at: clock() };
    return value;
  }

  // `atLeast` is the scan the caller already shows. Anything as new will do,
  // so a graph click never waits for the store when the file is open.
  return (atLeast) => {
    if (held && (clock() - held.at < trust || (atLeast != null && held.scan >= atLeast)))
      return Promise.resolve(held.value);
    busy ??= look().finally(() => {
      busy = null;
    });
    return busy;
  };
}
