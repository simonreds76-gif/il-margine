import { promises as fs } from "fs";
import path from "path";
import saved from "@/data/world-cup-2026-takers.json";
import { BASE_URL } from "@/lib/config";

/** The order as we had it before the tournament. The research file keeps its own spelling of each name. */
export type WorldCupTeam = {
  /** Name in the research file: it sets the address and the Google title. */ key: string;
  name: string; slug: string; url: string; crest: string; region: string; group: string;
  first: string; second: string; photos: (string | null)[];
  why: string; log: { date: string; text: string }[];
};
/** A penalty in the match itself. `rank` is where we had the taker: 1 first, 2 second, 0 neither. */
export type WorldCupPenalty = {
  date: string; team: string; opponent: string; score: string; round: string; minute: string;
  taker: string; outcome: "scored" | "saved" | "missed"; rank: number; note?: string;
};
export type WorldCupShootout = { date: string; round: string; winner: string; loser: string; score: string };

type Row = { team: string; confederation: string; group?: string };
type Saved = { name: string; first: string; second: string; why: string; log: string[][]; photos: (string | null)[] };

export const WORLD_CUP_PATH = "/penalty-takers/world-cup-2026";
export const WORLD_CUP_PENALTIES_URL = `${BASE_URL}${WORLD_CUP_PATH}`;
/** Last day the words on these pages changed. */
export const WORLD_CUP_PAGES_UPDATED = "2026-12-25";
export const WORLD_CUP_ORDER_DATE = "3 June 2026";

export const WORLD_CUP_REGIONS = [
  { key: "UEFA", label: "Europe" },
  { key: "CONMEBOL", label: "South America" },
  { key: "Concacaf", label: "North and Central America" },
  { key: "AFC", label: "Asia" },
  { key: "CAF", label: "Africa" },
  { key: "OFC", label: "Oceania" },
];

export const WORLD_CUP_GROUPS: Record<string, string[]> = {
  A: ["Mexico", "Korea Republic", "South Africa", "Czechia"],
  B: ["Canada", "Qatar", "Switzerland", "Bosnia and Herzegovina"],
  C: ["Brazil", "Morocco", "Scotland", "Haiti"],
  D: ["USA", "Paraguay", "Australia", "Turkiye"],
  E: ["Germany", "Cote d'Ivoire", "Ecuador", "Curacao"],
  F: ["Netherlands", "Japan", "Tunisia", "Sweden"],
  G: ["Belgium", "Egypt", "IR Iran", "New Zealand"],
  H: ["Spain", "Saudi Arabia", "Uruguay", "Cabo Verde"],
  I: ["France", "Senegal", "Norway", "Iraq"],
  J: ["Argentina", "Algeria", "Austria", "Jordan"],
  K: ["Portugal", "Uzbekistan", "Colombia", "Congo DR"],
  L: ["England", "Ghana", "Panama", "Croatia"],
};

const slugOf = (team: string) => team.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-zA-Z0-9]+/g, " ").trim().toLowerCase().replace(/\s+/g, "-");
const teams = saved.teams as Record<string, Saved>;

export const worldCupPenalties = saved.penalties as WorldCupPenalty[];
export const worldCupShootouts = saved.shootouts as WorldCupShootout[];
export const worldCupTeamName = (key: string) => teams[key]?.name ?? key;
/** "the Netherlands", "the USA", and every other country as it is. */
export const inSentence = (name: string) => /^(Netherlands|USA)$/.test(name) ? `the ${name}` : name;

export async function readWorldCupTeams(): Promise<WorldCupTeam[]> {
  const raw = await fs.readFile(path.join(process.cwd(), "data/goalscorer/world-cup-2026-penalty-takers.json"), "utf8");
  return (JSON.parse(raw).teams as Row[]).map(row => {
    const text = teams[row.team], slug = slugOf(row.team);
    return {
      key: row.team, name: text.name, slug, url: `${WORLD_CUP_PATH}/${slug}`, crest: `/team-logos/world-cup/small/${slug}.webp`,
      region: row.confederation, group: Object.keys(WORLD_CUP_GROUPS).find(group => WORLD_CUP_GROUPS[group].includes(row.team)) ?? "",
      first: text.first, second: text.second, photos: text.photos, why: text.why, log: text.log.map(([date, line]) => ({ date, text: line })),
    };
  }).sort((a, b) => a.name.localeCompare(b.name, "en"));
}

export const penaltiesOf = (key: string) => worldCupPenalties.filter(row => row.team === key);
export const shootoutsOf = (key: string) => worldCupShootouts.filter(row => row.winner === key || row.loser === key);
export const worldCupOutcome = { scored: "Scored", saved: "Saved", missed: "Missed" } as const;

/** What the whole tournament shows: how often our order was right. */
export function worldCupTotals(rows = worldCupPenalties) {
  // The note says where the first choice was when someone else took it.
  const firstOnPitch = rows.filter(row => row.rank === 1 || / was on the pitch$/.test(row.note ?? ""));
  return { taken: rows.length, scored: rows.filter(row => row.outcome === "scored").length, first: rows.filter(row => row.rank === 1).length, second: rows.filter(row => row.rank === 2).length, firstOnPitch: firstOnPitch.length };
}

const list = (words: string[]) => words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;

/** One sentence on what happened to this country's penalties. */
export function worldCupResult(team: WorldCupTeam): string {
  const rows = penaltiesOf(team.key), who = inSentence(team.name);
  const subject = who[0].toUpperCase() + who.slice(1);
  if (!rows.length) return `${subject} did not get a penalty in a match at the tournament.`;
  const lines = rows.map(row => `${row.taker} ${row.outcome === "scored" ? "scored" : row.outcome === "saved" ? "had one saved" : "missed"} against ${inSentence(worldCupTeamName(row.opponent))}`);
  return `${subject} had ${rows.length === 1 ? "one penalty" : `${["", "", "two", "three", "four"][rows.length]} penalties`} at the tournament: ${list(lines)}.`;
}

export const worldCupTeamTitle = (team: WorldCupTeam) => `${team.key} Penalty Taker | World Cup 2026`;
export function worldCupTeamDescription(team: WorldCupTeam) {
  const order = `${team.first} was the ${team.name} penalty taker at the 2026 World Cup, with ${team.second} next.`, full = `${order} ${worldCupResult(team)}`;
  return full.length <= 175 ? full : `${order} See every penalty they had at the tournament.`;
}
const possessive = (name: string) => `${inSentence(name)}${name.endsWith("s") ? "\u2019" : "\u2019s"}`;
export const worldCupTeamLead = (team: WorldCupTeam) => `${team.first} was ${possessive(team.name)} penalty taker at the 2026 World Cup, with ${team.second} next in line. ${worldCupResult(team)}`;
/** The name FIFA uses, when it is a different word and not only a missing accent. */
export const worldCupOfficialName = (team: WorldCupTeam) => slugOf(team.name) === slugOf(team.key) ? "" : team.key;

export function worldCupTeamFaq(team: WorldCupTeam) {
  const who = inSentence(team.name), shootouts = shootoutsOf(team.key).map(row => row.winner === team.key
    ? `They also won a shoot-out ${row.score} against ${inSentence(worldCupTeamName(row.loser))}.`
    : `They also lost a shoot-out ${row.score} to ${inSentence(worldCupTeamName(row.winner))}.`);
  return [
    { question: `Who is ${team.name}'s penalty taker?`, answer: `${team.first} was the first-choice penalty taker for ${who} at the 2026 World Cup. If he was not on the pitch, ${team.second} was next.` },
    { question: `Who takes penalties for ${who} at World Cup 2026?`, answer: [`${team.first} first, then ${team.second}.`, worldCupResult(team), ...shootouts].join(" ") },
    { question: `Who is the second penalty taker for ${who}?`, answer: `${team.second}. We had him behind ${team.first} going into the tournament.` },
  ];
}
