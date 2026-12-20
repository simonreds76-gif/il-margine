export type Move = {
  poll: number;
  sport: string;
  event: string;
  home: string;
  away: string;
  kickoff: number;
  competition: string;
  league: string;
  book: string;
  market: string;
  period: string;
  side: string;
  line: string;
  kind: "price" | "shift";
  old: string;
  new: string;
  drop: number | null;
  received: number;
  quoted: number;
  books: string[];
  leaders: string[];
  lag: number | null;
  uk: { at: number; book: string; price: number } | null;
};
export type Order = "largest" | "newest" | "soonest";
export type Step = {
  move: Move;
  lag: number;
  quoteLag: number;
  role: "First" | "Joint first" | "Confirmed" | "Further drop";
};

const priority = ["crown", "sbobet", "macau", "m8bet", "nova88", "hkjc"];
export const fixture = (m: Move) => [m.sport, m.event, m.kickoff].join("/");
const selection = (m: Move) => [fixture(m), m.market, m.period, m.line, m.side].join("/");
export const keyOf = (m: Move) => [selection(m), m.kind, m.poll, m.book].join("/");

export function ordered(rows: Move[], order: Order) {
  return [...rows].sort((a, b) => {
    const size = Number(b.drop) - Number(a.drop);
    const latest = b.poll - a.poll;
    const start = order === "soonest" ? a.kickoff - b.kickoff : 0;
    return (
      start ||
      (order === "newest" ? latest || size : size || latest) ||
      priority.indexOf(a.book) - priority.indexOf(b.book) ||
      keyOf(a).localeCompare(keyOf(b), "en")
    );
  });
}

export function groupByFixture(rows: Move[]) {
  const groups = new Map<string, Move[]>();
  for (const m of rows) {
    const id = fixture(m);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id)!.push(m);
  }
  return [...groups.values()];
}

// Index the unfiltered snapshot so a smaller move or a hidden book still counts.
// Within one scan the provider clocks are for display only. Detection is tied.
export function sequenceIndex(rows: Move[]) {
  const current = new Map<string, Move[]>();
  const series: Move[][] = [];
  const drops = rows
    .filter((m) => m.kind === "price" && Number(m.drop) > 0)
    .sort(
      (a, b) =>
        a.poll - b.poll || a.quoted - b.quoted || priority.indexOf(a.book) - priority.indexOf(b.book),
    );
  for (const m of drops) {
    const id = selection(m);
    let group = current.get(id);
    if (!group || m.poll - group[0].poll > 600) {
      group = [];
      series.push(group);
      current.set(id, group);
    }
    group.push(m);
  }
  const result = new Map<Move, Step[]>();
  for (const group of series) {
    const first = group[0];
    const earliest = Math.min(...group.map((m) => m.quoted));
    const joint = group[1]?.poll === first.poll;
    const seen = new Set<string>();
    const entries: Step[] = [];
    for (const move of group) {
      const opening = move.poll === first.poll;
      const role = seen.has(move.book)
        ? "Further drop"
        : opening
          ? joint
            ? "Joint first"
            : "First"
          : "Confirmed";
      seen.add(move.book);
      entries.push({
        move,
        role,
        quoteLag: Math.round(move.quoted - earliest),
        lag: opening ? 0 : Math.round(move.received - first.received),
      });
      result.set(move, entries);
    }
  }
  return result;
}

export function checkAt(now: number, due?: number | null) {
  if (!due) return now + 60;
  const saved = due + 30;
  if (now < saved) return saved;
  return now + (now - saved < 600 ? 60 : 300);
}
