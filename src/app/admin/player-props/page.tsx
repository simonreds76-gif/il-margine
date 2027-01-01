import { redirect } from "next/navigation";

import { adminFootballIdentity } from "@/lib/admin-football-identity";
import { isAdminSession } from "@/lib/admin-auth";
import { siteIdentities } from "@/lib/identity-images";
import { readPlayerRecord, type PaperTest } from "@/lib/player-props-record";
import { parseMonitorCsv } from "@/lib/monitor-csv";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { readTeamShotsLiveFile } from "@/lib/team-shots-live-files";
import { classifyTipIdentity } from "@/lib/tip-identity-match";
import Board from "./Board";
import Results from "./Results";
import { readSnapshot, savesRecord, withSaves, type SavesRecord, type Snapshot } from "./picks";
import { categoryFor, type Bookmaker, type Posted, type TipBase } from "./post";

export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";
export const metadata = { title: "Player props signals", robots: { index: false, follow: false } };

async function load<T>(name: string, read: (text: string) => T): Promise<T | null> {
  try {
    const file = await getSupabaseAdmin().storage.from("statshub-daily-private")
      .download(`football-evidence-v1/player-picks-v1/${name}.json`);
    return file.error || !file.data ? null : read(await file.data.text());
  } catch {
    return null;
  }
}

/** Adds the GK Saves v1 picks. Null for `saves` when its files cannot be read: the board then says so and shows the rest. */
async function addSaves(snapshot: Snapshot): Promise<{ snapshot: Snapshot; saves: { at: string; record: SavesRecord } | null }> {
  try {
    const [board, bets] = await Promise.all(["candidates", "shadow-signals"].map((n) => readTeamShotsLiveFile(`data/goalkeeper-saves/gk-saves-v1-${n}.csv`)));
    const rows = parseMonitorCsv(board), ledger = parseMonitorCsv(bets);
    if (!ledger.length || board == null) return { snapshot, saves: null };
    const map = siteIdentities();
    const id = (name: string) => map?.lookupPublic({ kind: "clubs", name })?.id ?? name;
    return {
      snapshot: withSaves(snapshot, rows, ledger, Date.now(), (a, b) => id(a) === id(b)),
      saves: { at: rows[0]?.generated_at ?? "", record: savesRecord(ledger) },
    };
  } catch {
    return { snapshot, saves: null };
  }
}

/** Match, player and date as the site writes them, for every signal. */
function tipBases(snapshot: Snapshot): Record<string, TipBase> {
  const map = siteIdentities();
  const matches = new Map(snapshot.matches.map((m) => [m.id, m]));
  const club = (name: string) => {
    const id = map?.lookupPublic({ kind: "clubs", name })?.id;
    return (id && map?.displayName("clubs", id)) || name;
  };
  return Object.fromEntries(snapshot.picks.map((p) => {
    const m = matches.get(p.match)!;
    const tip = {
      event: `${club(m.home)} vs ${club(m.away)}`, player: p.player, category: categoryFor(m.league),
      match_date: new Date(m.kickoff).toLocaleDateString("en-CA", { timeZone: "Europe/London" }),
    };
    const hit = map ? classifyTipIdentity(map, { market: "props", ...tip }) : null;
    const known = hit?.outcome === "linked";
    return [p.id, { event: tip.event, player: (known && hit.full_name) || p.player, category: tip.category, date: tip.match_date, known }];
  }));
}

/** Bookmakers for the form and the tips already up. Null when they cannot be read: then nothing can be posted, so nothing is posted twice. */
async function posting(bases: Record<string, TipBase>): Promise<{ bookmakers: Bookmaker[]; posted: Posted[] } | null> {
  try {
    const db = getSupabaseAdmin();
    const dates = [...new Set(Object.values(bases).map((b) => b.date))];
    const [books, tips] = await Promise.all([
      db.from("bookmakers").select("id, name").eq("active", true).order("name"),
      db.from("bets").select("event, player, selection, odds, stake, match_date").eq("market", "props").in("match_date", dates),
    ]);
    if (books.error || tips.error || !books.data?.length) return null;
    return { bookmakers: books.data, posted: (tips.data ?? []).map((t) => ({ ...t, player: t.player ?? "", selection: t.selection ?? "" })) as Posted[] };
  } catch {
    return null;
  }
}

const tab = "inline-flex min-h-11 items-center border-b-2 px-1 text-sm font-semibold";

export default async function PlayerProps({ searchParams }: { searchParams: Promise<{ show?: string }> }) {
  if (!(await isAdminSession())) redirect("/admin");
  const { show } = await searchParams;
  const test: PaperTest | null = show === "fouls-won" || show === "cards" || show === "long-odds" ? show : null;
  const results = show === "results" || test !== null;
  const props = results ? null : await load("current", readSnapshot);
  const { snapshot, saves } = props ? await addSaves(props) : { snapshot: null, saves: null };
  const record = results ? await load(test ?? "record", readPlayerRecord) : null;
  const badges: Record<string, string> = {};
  const bases = snapshot ? tipBases(snapshot) : {};
  const post = snapshot ? await posting(bases) : null;
  for (const m of snapshot?.matches ?? [])
    for (const club of [m.home, m.away]) badges[club] ??= adminFootballIdentity({ club }).badge;
  return (
    <main className="min-h-screen bg-[#0f1117] px-3 py-6 text-slate-100 sm:px-6 sm:py-8">
      <div className="mx-auto max-w-7xl">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs font-semibold text-emerald-300">Private until you post a tip</p>
            <h1 className="mt-1 text-2xl font-bold sm:text-3xl">Player props signals</h1>
          </div>
          <a href="/admin" className="inline-flex min-h-11 items-center text-sm text-emerald-200 underline underline-offset-4">Back to Admin</a>
        </header>
        <nav aria-label="Player props" className="mb-5 flex gap-5 overflow-x-auto whitespace-nowrap border-b border-slate-700">
          <a href="/admin/player-props" aria-current={results ? undefined : "page"} className={`${tab} ${results ? "border-transparent text-slate-300" : "border-emerald-400 text-white"}`}>Signals</a>
          <a href="/admin/player-props?show=results" aria-current={results && !test ? "page" : undefined} className={`${tab} ${results && !test ? "border-emerald-400 text-white" : "border-transparent text-slate-300"}`}>Results and ROI</a>
          {([["fouls-won", "Fouls won test"], ["cards", "Cards test"], ["long-odds", "Long odds test"]] as const).map(([key, label]) => (
            <a key={key} href={`/admin/player-props?show=${key}`} aria-current={test === key ? "page" : undefined} className={`${tab} ${test === key ? "border-emerald-400 text-white" : "border-transparent text-slate-300"}`}>{label}</a>
          ))}
        </nav>
        {snapshot ? (
          <Board snapshot={snapshot} saves={saves} badges={badges} bases={bases} post={post} />
        ) : record ? (
          <Results key={test ?? "signals"} record={record} test={test} />
        ) : (
          <p role="alert" className="rounded-xl border border-amber-700 p-4 text-amber-200">
            The saved {results ? "results" : "signals"} could not be loaded. This does not mean there are none. Refresh to try again.
          </p>
        )}
      </div>
    </main>
  );
}
