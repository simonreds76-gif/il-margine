import "server-only";
import { readFile, stat } from "node:fs/promises";
import { gzipSync } from "node:zlib";
import { fileMark, loadPair, loadRecord } from "@/lib/odds-drop-store.mjs";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { createOpener } from "./opener";
import { buildList, matchOf, scanOf, type Scope, type Snapshot } from "./rows";

export const SPORTS = ["football", "basketball"] as const;
export type Sport = (typeof SPORTS)[number];
export type Pair = Record<Sport, Snapshot | null>;

const directory = process.env.ODDS_DROP_DIRECTORY;
const files = SPORTS.map((sport) => [sport, `${directory}/${sport}.json`] as const);

function checked(sport: Sport, text: string): Snapshot | null {
  const data = JSON.parse(text);
  const same = (rows: unknown): rows is Snapshot["moves"] =>
    Array.isArray(rows) && rows.every((m) => m.sport === sport);
  return data.sport === sport && data.health && same(data.moves) && (data.leadIn == null || same(data.leadIn))
    ? data
    : null;
}

// Set only on a private local copy. The hosted site reads the store.
const local = {
  mark: async () =>
    (await Promise.all(files.map(([, path]) => stat(/* turbopackIgnore: true */ path).catch(() => null))))
      .map((f) => f?.mtimeMs ?? 0)
      .join("|"),
  open: async (): Promise<Pair> => {
    const [football, basketball] = await Promise.all(
      files.map(async ([sport, path]) => {
        try {
          return checked(sport, await readFile(/* turbopackIgnore: true */ path, "utf8"));
        } catch {
          return null;
        }
      }),
    );
    return { football, basketball };
  },
};
const hosted = {
  mark: () => fileMark(getSupabaseAdmin().storage) as Promise<string | null>,
  open: () => loadPair(getSupabaseAdmin().storage, process.env.SUPABASE_SERVICE_ROLE_KEY) as Promise<Pair>,
};

const opened = createOpener<Pair>({
  ...(directory ? local : hosted),
  scanOf: (pair) => Math.max(scanOf(pair.football), scanOf(pair.basketball)),
});

// Built once per scan and dropped with it.
const built = new WeakMap<Snapshot, Partial<Record<Scope, Buffer>>>();

// The list as compressed JSON, with the scan it belongs to and what it took,
// in ms: opening the file (0 when it was open) and building the list.
export async function packedList(sport: Sport, scope: Scope) {
  const start = performance.now();
  const data = (await opened())?.[sport];
  const open = performance.now() - start;
  if (!data) return null;
  if (!built.has(data)) built.set(data, {});
  const lists = built.get(data)!;
  const body = (lists[scope] ??= gzipSync(JSON.stringify(buildList(data, scope, Date.now() / 1000)), { level: 5 }));
  return { scan: scanOf(data), body, took: { open, build: performance.now() - start - open } };
}

// One match as compressed JSON, or null when it is not in the scan.
export async function oneMatch(sport: Sport, fx: string, atLeast?: number) {
  const data = (await opened(atLeast))?.[sport];
  const match = data && matchOf(data, fx);
  return match ? gzipSync(JSON.stringify(match)) : null;
}

// The lab's paper record as compressed JSON, or null when there is none yet.
// The lab writes it once a day, so one read is kept for a minute.
let record: { body: Buffer | null; at: number } | null = null;
export async function paperRecord() {
  if (directory) return null;
  if (record && Date.now() - record.at < 60_000) return record.body;
  const found = await loadRecord(getSupabaseAdmin().storage, process.env.SUPABASE_SERVICE_ROLE_KEY);
  record = { body: found ? gzipSync(JSON.stringify(found)) : null, at: Date.now() };
  return record.body;
}
