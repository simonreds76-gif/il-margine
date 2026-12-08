import "server-only";
import { readSavedDeskObject } from "./reader";
import type { CoverageReport, CoverageRow, FixtureProgramme } from "./coverage-types";

async function readProgrammes(day: string, tour: CoverageReport["tour"]): Promise<Record<string,FixtureProgramme>> {
  try {
    type Groups = Record<string,FixtureProgramme["groups"]>;
    const p = await readSavedDeskObject<{schema:number; day:string; observed:string; checked:string; retained:boolean;
      tours: Groups; playingDays?:Record<string,Groups> }>("presentation/next-singles-v1/"+day+".json");
    if (p.schema !== 1 || p.day !== day || !Number.isFinite(Date.parse(p.observed)) || !Number.isFinite(Date.parse(p.checked))) return {};
    const result: Record<string,FixtureProgramme> = {};
    for (const [date,tours] of Object.entries({...p.playingDays,[day]:p.tours})) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
    const groups = tours[tour].map(g => {
      if (typeof g.name !== "string" || !Number.isSafeInteger(g.odds) || g.odds < 0 || !Number.isSafeInteger(g.drops) || g.drops < 0) throw new Error();
      const matches = g.matches.map(({home,away,start}) => {
        if (typeof home !== "string" || typeof away !== "string" || !Number.isFinite(Date.parse(start)) ||
            new Date(start).toISOString().slice(0,10) !== date) throw new Error();
        return {home,away,start};
      });
      const lastMoves = (g.lastMoves ?? []).filter(m=>typeof m.selection === "string" && typeof m.home === "string" &&
        typeof m.away === "string" && m.start.slice(0,10) === date && Date.parse(m.before) < Date.parse(m.after) &&
        Date.parse(m.after) < Date.parse(m.start) && Number.isFinite(m.old) && Number.isFinite(m.new) &&
        m.old > m.new && m.new > 1).map(({home,away,start,selection,before,after,old,new:price})=>
        ({home,away,start,selection,before,after,old,new:price}));
      return {name:g.name,odds:g.odds,drops:g.drops,matches,lastMoves};
    });
    result[date] = {day:date,observed:p.observed,checked:p.checked,retained:p.retained===true,groups};
    }
    return result;
  } catch { return {}; }
}

export async function readCoverage(tour: CoverageReport["tour"]): Promise<CoverageReport | null> {
  const today = new Date().toISOString().slice(0,10);
  const tomorrow = new Date(Date.parse(today+"T00:00:00Z")+86400000).toISOString().slice(0,10);
  const programme = readProgrammes(tomorrow,tour);
  try {
    const packet = await readSavedDeskObject<{
      schema: number; observed: string;
      tours: Partial<Record<CoverageReport["tour"], Pick<CoverageReport,"calendarComplete"|"days">>>;
    }>("presentation/tournament-coverage-v1/latest.json");
    const part = packet.tours?.[tour];
    if (packet.schema !== 1 || !Number.isFinite(Date.parse(packet.observed)) ||
        typeof part?.calendarComplete !== "boolean" || !part.days) return null;
    const days: CoverageReport["days"] = {};
    for (const [date, rows] of Object.entries(part.days)) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Array.isArray(rows)) return null;
      days[date] = rows.map((row): CoverageRow => {
        const count = (x: unknown) => typeof x === "number" && Number.isSafeInteger(x) && x >= 0;
        if (typeof row.name !== "string" || (row.scheduled !== null && !count(row.scheduled))
            || !count(row.odds) || !count(row.drops)) throw new Error("Invalid coverage");
        return {name: row.name, scheduled: row.scheduled, odds: row.odds, drops: row.drops, retained: row.retained === true};
      });
    }
    if (Object.keys(days).length !== 2) return null;
    const programmes = await programme, nextDay = programmes[tomorrow];
    if (nextDay && !(tomorrow in days)) return {tour,observed:nextDay.observed,calendarComplete:false,days:{[today]:[],[tomorrow]:[]},nextDay,programmes};
    return {tour, observed: packet.observed, calendarComplete: part.calendarComplete, days,nextDay,programmes};
  } catch {
    const programmes = await programme, nextDay=programmes[tomorrow];
    return nextDay ? {tour,observed:nextDay.observed,calendarComplete:false,days:{[today]:[],[tomorrow]:[]},nextDay,programmes} : null;
  }
}
