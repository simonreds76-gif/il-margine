// The six Asian books, in a fixed order. A book keeps its colour everywhere.
// Colours are the validated dark-surface categorical set (worst adjacent
// colour-blind separation 11.1, all above 3:1 on the panel).
export const BOOKS: Record<string, { name: string; short: string; color: string }> = {
  crown: { name: "Crown", short: "Crown", color: "#338ced" },
  sbobet: { name: "SBOBet", short: "SBO", color: "#e76624" },
  macau: { name: "Macau", short: "Macau", color: "#00a888" },
  m8bet: { name: "M8bet", short: "M8", color: "#d28e05" },
  nova88: { name: "Nova88", short: "Nova", color: "#e24d8b" },
  hkjc: { name: "HKJC", short: "HKJC", color: "#9887ef" },
};
export const bookName = (id: string) => BOOKS[id]?.name ?? id;
export const bookColor = (id: string) => BOOKS[id]?.color ?? "#94a8b6";

const uk = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", ...o });
const HMS = uk({ hour: "2-digit", minute: "2-digit", second: "2-digit" });
const HM = uk({ hour: "2-digit", minute: "2-digit" });
const DAY = uk({ day: "2-digit", month: "short" });
const WEEKDAY = uk({ weekday: "short" });
// All take seconds.
export const hms = (t: number) => HMS.format(t * 1000);
export const hm = (t: number) => HM.format(t * 1000);
export const day = (t: number) => DAY.format(t * 1000);
export const kickoffText = (t: number, now: number) =>
  (day(t) === day(now) ? "" : WEEKDAY.format(t * 1000) + " ") + hm(t);
export function span(seconds: number) {
  const n = Math.max(0, Math.round(seconds));
  if (n < 60) return n + "s";
  if (n < 3600) return Math.floor(n / 60) + "m" + (n < 600 && n % 60 ? " " + (n % 60) + "s" : "");
  if (n < 86400) return Math.floor(n / 3600) + "h " + Math.floor((n % 3600) / 60) + "m";
  return Math.floor(n / 86400) + "d " + Math.floor((n % 86400) / 3600) + "h";
}
export const odds = (v: string | number) =>
  Number(v).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
