export type FreshnessRow = {
  id: string;
  label: string;
  state: string;
  tools: string[];
  writer: string | null;
  cadence: string;
  lastUpdate: string | null;
  detail: string;
};

export type FreshnessReport = {
  checkedAt: string | null;
  rows: FreshnessRow[];
  problems: number;
  dbNewest: Record<string, string | null>;
};

const PROBLEMS = new Set(["STALE", "FAILED", "MISSING", "NO_WRITER", "GAP", "INVALID"]);
const text = (v: unknown) => (typeof v === "string" ? v : "");
const object = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

export const isProblem = (state: string) => PROBLEMS.has(state);

/** Problems first, then current inputs. Unknown shapes give an empty report, never an invented "all clear". */
export function parseFreshness(payload: unknown): FreshnessReport | null {
  const p = object(payload);
  if (!Array.isArray(p.inputs)) return null;
  const rows: FreshnessRow[] = p.inputs.map(object).filter(r => text(r.id)).map(r => ({
    id: text(r.id),
    label: text(r.label) || text(r.id),
    state: text(r.state) || "MISSING",
    tools: Array.isArray(r.tools) ? r.tools.map(String) : [],
    writer: typeof r.writer === "string" ? r.writer : null,
    cadence: text(r.cadence),
    lastUpdate: typeof r.last_update === "string" ? r.last_update : null,
    detail: text(r.detail),
  }));
  rows.sort((a, b) => Number(isProblem(b.state)) - Number(isProblem(a.state)));
  const db = object(p.db_newest_rows);
  const dbNewest: Record<string, string | null> = {};
  for (const [k, v] of Object.entries(db)) dbNewest[k] = typeof v === "string" ? v : null;
  return { checkedAt: typeof p.checked_at === "string" ? p.checked_at : null, rows, problems: rows.filter(r => isProblem(r.state)).length, dbNewest };
}
