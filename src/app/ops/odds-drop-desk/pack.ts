// The list travels as columns: one array per field instead of one object per
// row, which is smaller to send and to read. Any field a row has is
// carried along, so a new one needs no change here.
import type { RunPoint } from "./moves";

export type Columns = { size: number; fields: Record<string, unknown[]> };

export function toColumns(rows: object[]): Columns {
  const fields: Record<string, unknown[]> = {};
  rows.forEach((row, i) => {
    for (const [name, value] of Object.entries(row)) {
      if (value == null) continue;
      (fields[name] ??= new Array(rows.length).fill(null))[i] = value;
    }
  });
  return { size: rows.length, fields };
}

export function fromColumns<T>({ size, fields }: Columns): T[] {
  const rows = Array.from({ length: size }, () => ({}) as Record<string, unknown>);
  for (const [name, values] of Object.entries(fields))
    for (let i = 0; i < size; i++) if (values[i] != null) rows[i][name] = values[i];
  return rows as T[];
}

// Graph stretches, with every time written as the step from the one before.
export const packRuns = (runs: RunPoint[]) =>
  runs.flatMap(([t, price, end, joined], i) => [t - (i ? runs[i - 1][2] : 0), price, end - t, joined]);

export function unpackRuns(flat: number[]) {
  const runs: RunPoint[] = [];
  let at = 0;
  for (let i = 0; i < flat.length; i += 4) {
    const t = at + flat[i];
    at = t + flat[i + 2];
    runs.push([t, flat[i + 1], at, flat[i + 3]]);
  }
  return runs;
}
