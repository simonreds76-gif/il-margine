import { countryFlag } from "../../lib/country-flag.mjs";
import type { Venue } from "./DeskParts";

/** One tournament of our daily export: "M15 Bali 5", "Brisbane International - Brisbane", with its three-letter country. */
export type HostTournaments = { schema: number; tournaments: { tour: string; name: string; date: string; country: string }[] };

const DAY = 86_400_000;
const names = new Intl.DisplayNames("en-GB", { type: "region" });
const compact = (s: string) => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "");
// A second event in the same town carries a number. The board may leave it out.
const unnumbered = (s: string) => s.replace(/\s+\d+$/, "");
const UNITED = /^united cup\b/i;

function labels(name: string) {
  const plain = name.replace(/^\s*(?:[MW]\d+|\$?\d+K)(?:\s*\+\s*H)?\s+/i, "").replace(/\s+challenger$/i, "");
  return new Set([plain, ...plain.split(" - ")].flatMap(s => [compact(s), compact(unnumbered(s.trim()))]).filter(Boolean));
}

/** The country a tournament is played in, only when every matching event of that tour and week agrees. Never a player's country. */
export function hostCountry(saved: HostTournaments | null, host: string, tour: string, day: string): Venue | null {
  if (saved?.schema !== 1 || !Array.isArray(saved.tournaments) || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
  const at = Date.parse(day), united = UNITED.test(host);
  const wanted = new Set([compact(host), compact(unnumbered(host.replace(/\s+challenger$/i, "")))]);
  // Main tour events can run two weeks and start with qualifying; the others finish inside one.
  const last = tour === "ATP" || tour === "WTA" ? 15 : 9;
  const found = new Map<string | null, string>();
  for (const t of saved.tournaments) {
    const from = Date.parse(t.date);
    if (!(at >= from - 4 * DAY && at <= from + last * DAY)) continue;
    if (united ? !UNITED.test(t.name) : t.tour !== tour || ![...labels(t.name)].some(n => wanted.has(n))) continue;
    found.set(countryFlag(t.country), t.country);
  }
  const [flag, short] = [...found][0] ?? [];
  if (found.size !== 1 || !flag) return null;
  const code = flag.replace(/^.*\/|\.png$/g, "");
  return { code, name: names.of(code.toUpperCase()) ?? code.toUpperCase(), flag, short };
}
