import type { FetchResult, Source } from "./football-image-response";
type Permit = { lease?: string; retry_at?: number; busy?: boolean };
export type Backend = {
  begin: (key: string) => Promise<Permit>;
  finish: (
    key: string,
    lease: string,
    state: FetchResult["state"],
  ) => Promise<number>;
  cached: (key: string, fill: () => Promise<string>) => Promise<string>;
};
class Delayed extends Error {
  constructor(readonly until: number) {
    super("Image temporarily unavailable");
  }
}
class Busy extends Error {}
const running = new Map<string, Promise<Source>>();

// Positive, resized bytes may enter the site cache. Failures throw out of the cache callback.
export function sharedSource(
  key: string,
  backend: Backend,
  fetchImage: () => Promise<FetchResult>,
  now = Date.now,
): Promise<Source> {
  const previous = running.get(key);
  if (previous) return previous;
  const run = async (): Promise<Source> => {
    const end = now() + 6500;
    do {
      try {
        const encoded = await backend.cached(key, async () => {
          const permit = await backend.begin(key);
          if (permit.retry_at) throw new Delayed(permit.retry_at);
          if (!permit.lease) throw new Busy();
          let result: FetchResult;
          try {
            result = await fetchImage();
          } catch {
            result = { state: "temporary" };
          }
          const deadline = await backend.finish(
            key,
            permit.lease,
            result.state,
          );
          if (result.state !== "ready") throw new Delayed(deadline);
          return Buffer.from(result.bytes).toString("base64");
        });
        return { bytes: Buffer.from(encoded, "base64") };
      } catch (e) {
        if (e instanceof Delayed) return { retryAt: e.until };
        if (!(e instanceof Busy)) throw e;
        await new Promise((r) => setTimeout(r, 150));
      }
    } while (now() < end);
    return { retryAt: now() };
  };
  const result = run().finally(() => running.delete(key));
  running.set(key, result);
  return result;
}
