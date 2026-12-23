// Browser side of the list: filters, sorting and grouping of the rows the
// server built. No odds are worked out here.
import { leagueInfo } from "./leagues";
import { feed, fixture, keyOf, selection, type Base, type Entry, type Order, type View } from "./moves";
import { fromColumns } from "./pack";
import type { BetRow, Call, DeskList, DeskRow, SteamRow, WireRow, WireSteam } from "./rows";
import { GRACE, WAIT } from "./verdict";

export type SteamItem = SteamRow & { first: DeskRow };
export type Desk = Omit<DeskList, "rows" | "steams" | "matches" | "orders"> & {
  rows: DeskRow[];
  steams: SteamItem[];
  labels: Map<string, ReturnType<typeof leagueInfo>>;
};
export type Filters = {
  view: View;
  sort: Order;
  league: string;
  book: string;
  market: string;
  period: string;
  query: string;
  cutoff: number;
  minBooks: number;
  hideLate: boolean;
  pullbacks: boolean;
  blips: boolean;
  upcoming: boolean;
};

export function unpack({ rows: wire, steams, matches, orders, ...rest }: DeskList): Desk {
  const rows = fromColumns<WireRow>(wire).map(({ m, o, ...row }): DeskRow => ({
    ...matches[m],
    ...row,
    drop: row.drop ?? null,
    ...(o != null && { order: orders[o] }),
  }));
  return {
    ...rest,
    rows,
    steams: fromColumns<WireSteam>(steams).map(({ row, ...st }) => ({ ...st, first: rows[row] })),
    labels: new Map(rest.names.map(([id, raw]) => [id, leagueInfo(rest.sport, id, raw)])),
  };
}

// The paper verdict as it stands at `now`. The server works it out once per
// scan, so between scans the page only applies the two clock rules: none in
// the last two minutes, and none from odds older than their 420 seconds.
export function shownCall(c: Call, kickoff: number, now: number, at: number): (Call & { old?: boolean }) | null {
  if (!c.moved || now >= kickoff) return null;
  if (!c.verdict) return c;
  if (now > at + GRACE) return { moved: c.moved, old: true };
  if (kickoff - now < WAIT) return { ...c, verdict: "Skip", grade: "D", reason: "Under two minutes to kick-off." };
  return c;
}

// The verdict that belongs to an opened move, else the latest on its selection.
export function callFor(desk: Desk, sel: string, key: string): DeskRow | undefined {
  const own = desk.rows.filter((r) => r.moved && selection(r) === sel);
  return own.find((r) => keyOf(r) === key) ?? own.sort((a, b) => b.received - a.received)[0];
}

function matcher(desk: Desk, f: Filters, now: number): (m: Base) => boolean {
  const words = f.query.trim().toLowerCase();
  return (m) =>
    (!f.upcoming || m.kickoff > now) &&
    (!f.league || f.league === m.league) &&
    (!f.market || f.market === m.market) &&
    (!f.period || f.period === m.period) &&
    (!words ||
      (m.home + " v " + m.away + " " + (desk.labels.get(m.league)?.search ?? m.competition))
        .toLowerCase()
        .includes(words));
}

export function entriesOf(desk: Desk, f: Filters, now: number): Entry<DeskRow>[] {
  const fits = matcher(desk, f, now);
  return feed(
    desk.rows.filter((m) => (!f.book || f.book === m.book) && fits(m)),
    {
      view: f.view,
      cutoff: f.cutoff,
      order: f.sort,
      minBooks: f.minBooks,
      hideLate: f.hideLate,
      books: (m) => m.order?.length ?? 1,
      skip: (m) => (!f.pullbacks && m.tag === "pullback") || (!f.blips && m.undone != null),
    },
  );
}

const strength = (x: SteamItem) => x.order.length * 100 + x.median;
const bySort = (sort: Order) => (x: SteamItem, y: SteamItem) =>
  (sort === "soonest" ? x.first.kickoff - y.first.kickoff : 0) ||
  (sort === "newest" ? y.end - x.end : 0) ||
  strength(y) - strength(x);

// The Bets of the last 24 hours. Started matches belong to it, so the
// Upcoming switch does not apply. "Biggest" is the biggest edge.
export function betsOf(desk: Desk, f: Filters, passed: number): BetRow[] {
  return desk.bets
    .filter(matcher(desk, { ...f, upcoming: false }, passed))
    .sort(
      (x, y) =>
        (f.sort === "soonest" ? x.kickoff - y.kickoff : 0) ||
        (f.sort === "largest" ? y.edge! - x.edge! : 0) ||
        y.taken - x.taken,
    );
}

// Consensus moves use every book, whatever the Book filter says.
export function steamsOf(desk: Desk, f: Filters, now: number): SteamItem[][] {
  const fits = matcher(desk, f, now);
  const byMatch = new Map<string, SteamItem[]>();
  for (const st of desk.steams) {
    if (!fits(st.first)) continue;
    const id = fixture(st.first);
    if (!byMatch.has(id)) byMatch.set(id, []);
    byMatch.get(id)!.push(st);
  }
  const newest = f.sort === "newest";
  const groups = [...byMatch.values()].map((list) =>
    list.sort((x, y) => (newest ? y.end - x.end : 0) || strength(y) - strength(x)),
  );
  return groups.sort((x, y) => bySort(f.sort)(x[0], y[0]));
}

// The paper verdicts standing right now, one per selection: its latest
// consensus move. Same filters as Steam, whatever view is open.
export type CallName = "Bet" | "Watch" | "Skip";
export function callsOf(desk: Desk, f: Filters, passed: number, now: number, at: number) {
  const fits = matcher(desk, f, passed);
  const latest = new Map<string, SteamItem>();
  for (const st of desk.steams) {
    if (!fits(st.first)) continue;
    const id = selection(st.first);
    if ((latest.get(id)?.end ?? 0) < st.end) latest.set(id, st);
  }
  const out: Record<CallName, SteamItem[]> & { none: number; old: boolean } = {
    Bet: [],
    Watch: [],
    Skip: [],
    none: 0,
    old: false,
  };
  for (const st of [...latest.values()].sort(bySort(f.sort))) {
    const call = shownCall(st, st.first.kickoff, now, at);
    if (!call) continue;
    if (call.verdict) out[call.verdict].push(st);
    else out.none++;
    if (call.old) out.old = true;
  }
  return out;
}
