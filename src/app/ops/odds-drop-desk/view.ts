// Browser side of the list: filters, sorting and grouping of the rows the
// server built. No odds are worked out here.
import { leagueInfo } from "./leagues";
import { feed, fixture, type Entry, type Order, type View } from "./moves";
import { fromColumns } from "./pack";
import type { DeskList, DeskRow, SteamRow, WireRow, WireSteam } from "./rows";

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

function matcher(desk: Desk, f: Filters, now: number) {
  const words = f.query.trim().toLowerCase();
  return (m: DeskRow) =>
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
  const strength = (x: SteamItem) => x.order.length * 100 + x.median;
  const newest = f.sort === "newest";
  const groups = [...byMatch.values()].map((list) =>
    list.sort((x, y) => (newest ? y.end - x.end : 0) || strength(y) - strength(x)),
  );
  return groups.sort(
    (x, y) =>
      (f.sort === "soonest" ? x[0].first.kickoff - y[0].first.kickoff : 0) ||
      (newest ? y[0].end - x[0].end : 0) ||
      strength(y[0]) - strength(x[0]),
  );
}
