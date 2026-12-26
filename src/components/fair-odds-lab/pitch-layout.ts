export type RoleGroup = "GK" | "DEF" | "MID" | "FWD" | "UNK";

const groups: [RoleGroup, RegExp][] = [
  ["GK", /^(?:G|GK|GOALKEEPER|KEEPER)$/],
  ["DEF", /^(?:D|DEF|DEFENDER|CB|LB|RB|LCB|RCB|LWB|RWB|WB|SW|DC|DL|DR|FB)$/],
  ["MID", /^(?:M|MID|MIDFIELDER|CM|DM|CDM|AM|CAM|LM|RM|LCM|RCM|LDM|RDM|LCDM|RCDM|LAM|RAM|MC|ML|MR|DMC|AMC)$/],
  ["FWD", /^(?:F|FW|FWD|FORWARD|ATT|ATTACKER|ST|CF|LW|RW|LF|RF|SS|LS|RS|STRIKER|WINGER|AML|AMR)$/],
];

/** A reported role only. An unrecognised or missing role stays unknown; it is never guessed from the name or shirt number. */
export function roleGroup(role?: string | null): RoleGroup {
  const key = (role ?? "").trim().toUpperCase();
  return groups.find(([, pattern]) => pattern.test(key))?.[0] ?? "UNK";
}

export const roleGroupLabel: Record<RoleGroup, string> = {
  GK: "Goalkeeper", DEF: "Defenders", MID: "Midfielders", FWD: "Forwards", UNK: "Position not reported",
};

type Placeable = { role: string | null; row: number | null; slot: number | null; line?: number | null };

function formationCounts(formation: string | null) {
  const counts = formation?.split("-").map(Number);
  return counts && counts.length >= 2 && counts.every(n => Number.isInteger(n) && n >= 1 && n <= 6) &&
    counts.reduce((a, b) => a + b, 0) === 10 ? counts : null;
}

/**
 * How one XI can honestly be drawn, in order of evidence:
 *  - "positioned": the reported formation with a row and slot for every player (shared with the fixture view);
 *  - "lines": the reported formation lines, with players in the order supplied (no left/right claim);
 *  - "grouped": goalkeeper, defenders, midfielders, forwards and unknown roles, in the order supplied.
 * Rows are returned attack-first. Nothing is placed at random and no formation is invented.
 */
export function pitchRows<T extends Placeable>(formation: string | null, players: T[]) {
  const counts = formationCounts(formation);
  const lineOf = (p: T) => p.row ?? p.line ?? null;
  if (counts && players.length === 11) {
    const expected = [1, ...counts];
    const byLine = expected.map((_, i) => players.filter(p => lineOf(p) === i - 1));
    if (byLine.every((group, i) => group.length === expected[i])) {
      const positioned = byLine.every(group => group.every(p => p.row !== null && p.slot !== null && Number.isInteger(p.slot)) &&
        new Set(group.map(p => p.slot)).size === group.length && group.every(p => p.slot! >= 0 && p.slot! < group.length));
      const rows = byLine.map(group => positioned ? [...group].sort((a, b) => a.slot! - b.slot!) : group).reverse();
      return { layout: positioned ? "positioned" as const : "lines" as const, rows: rows.map(row => ({ label: "", players: row })), unknown: [] as T[] };
    }
  }
  const order: RoleGroup[] = ["FWD", "MID", "DEF", "GK"];
  return {
    layout: "grouped" as const,
    rows: order.map(group => ({ label: roleGroupLabel[group], players: players.filter(p => roleGroup(p.role) === group) }))
      .filter(row => row.players.length > 0),
    unknown: players.filter(p => roleGroup(p.role) === "UNK"),
  };
}
