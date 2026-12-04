import "server-only";
import records from "@/data/football-fixture-scorer-model.json";
import { researchNameKey } from "./football-research-links";
import type { BoardFixture } from "@/components/fair-odds-lab/daily-board-data";

type Player = {name:string; role:string; row:number|null; slot:number|null};
type ForecastPlayer = Player & {probability?:number; minutes?:number; limited?:boolean; inputThrough?:string|null};
type Selection = {
  club:string|null; status:string; formation:string|null; taker:string|null; rank:number|null;
  hierarchy:string[]; players:Player[];
};
type ForecastTeam = Omit<Selection,"players"> & {reason:string; players:ForecastPlayer[]};
type Forecast = {league:string; kickoff:string; generatedAt:string; publishedAt:string; teams:ForecastTeam[]};

function sameSelection(selected: Selection, priced: Selection) {
  if (!selected.club || priced.club !== selected.club || selected.status !== priced.status ||
      !selected.formation || selected.formation !== priced.formation || selected.taker !== priced.taker ||
      selected.rank !== priced.rank || selected.hierarchy.length !== priced.hierarchy.length ||
      !selected.hierarchy.every((name,i) => researchNameKey(name) === priced.hierarchy[i])) return false;
  const players = new Map(priced.players.map(p => [p.name,p]));
  return players.size === 11 && new Set(selected.players.map(p => p.name)).size === 11 &&
    selected.players.length === 11 && selected.players.every(player => {
      const other = players.get(player.name);
      return other && other.role === player.role && other.row === player.row && other.slot === player.slot;
    });
}

/** A changed opponent, status, tactical assignment or published hierarchy expires the pair. */
export function exactScorerForecast(league:string,kickoff:string,teams:Selection[],changedAt:string|null,now:number) {
  const start = Date.parse(kickoff);
  const changed = Date.parse(changedAt ?? "");
  const matches = (records as Forecast[]).filter(f => f.league === league && Date.parse(f.kickoff) === start &&
    f.teams.length === 2 && teams.length === 2 && f.teams.every((t,i) => sameSelection(teams[i],t)));
  if (matches.length !== 1) return null;
  const forecast = matches[0];
  const generated = Date.parse(forecast.generatedAt), published = Date.parse(forecast.publishedAt);
  return Number.isFinite(changed) && generated >= changed && generated <= published &&
    published <= now && published < start ? forecast : null;
}

type LiveSelection = Selection & {
  identity:(name:string) => string|null;
  guideVerified:boolean;
  playerNames:string[];
};

/** A currently published board can supersede a saved run only with its complete, exact XI pair. */
export function liveScorerForecast(fixture:BoardFixture, publishedAt:string|null, selected:LiveSelection[],
    changedAt:string|null, now:number):Forecast|null {
  const changed=Date.parse(changedAt ?? ""), published=Date.parse(publishedAt ?? ""), kickoff=Date.parse(fixture.kickoffUtc);
  if (!publishedAt || !Number.isFinite(changed) || !Number.isFinite(published) || published>now || published>=kickoff ||
      selected.length!==2 || fixture.teams.length!==2 || fixture.lineupStatus==="pending") return null;
  const generatedTimes=new Set<number>();
  const teams:ForecastTeam[]=[];
  for (const [i,board] of fixture.teams.entries()) {
    const side=selected[i];
    // Two unpositioned XIs can still identify a current player forecast. Never
    // borrow a tactical shape for it from an older set of players.
    if (!side.club || !side.guideVerified || !board.lineupComplete || side.status!==fixture.lineupStatus ||
        (side.formation || null)!==(board.formation || null) || board.players.length!==11 || side.players.length!==11) return null;
    const names=board.players.map(p=>side.identity(p.name));
    const displayed=side.playerNames.map(side.identity);
    if (names.some(n=>!n) || new Set(names).size!==11 || new Set(displayed).size!==11 ||
        displayed.some(n=>!n || !names.includes(n))) return null;
    const active=board.players.filter(p=>p.penaltyActive);
    const expected=side.taker===null ? null : side.identity(side.playerNames[side.players.findIndex(p=>p.name===side.taker)] ?? "");
    if ((side.taker!==null && !expected) || (board.activePenaltyTaker && !side.identity(board.activePenaltyTaker)) ||
        (board.activePenaltyTaker ? side.identity(board.activePenaltyTaker) : null)!==expected ||
        active.length!==(expected===null ? 0 : 1) || (active[0] && side.identity(active[0].name)!==expected)) return null;
    const players:ForecastPlayer[]=[];
    for (const [j,player] of side.players.entries()) {
      const source=board.players[names.indexOf(displayed[j])];
      const probability=source.modelProbability;
      const out:ForecastPlayer={...player};
      if (probability!=null) {
        const generated=Date.parse(source.modelGeneratedAt ?? "");
        if (!Number.isFinite(generated) || generated<changed || generated>published || !(probability>0 && probability<1) ||
            player.role==="GK" || !["available","limited_data"].includes(source.pricingStatus)) return null;
        generatedTimes.add(generated);
        out.probability=probability;
        out.limited=source.pricingStatus==="limited_data";
        out.minutes=source.expectedMinutes ?? undefined;
        const through=Date.parse(source.inputThrough ?? "");
        out.inputThrough=Number.isFinite(through) && through<=generated ? source.inputThrough : null;
      }
      players.push(out);
    }
    teams.push({club:side.club,status:side.status,formation:side.formation,taker:side.taker,rank:side.rank,
      hierarchy:side.hierarchy.map(researchNameKey),players,reason:""});
  }
  if (generatedTimes.size!==1) return null;
  return {league:fixture.league,kickoff:fixture.kickoffUtc,generatedAt:new Date([...generatedTimes][0]).toISOString(),publishedAt,teams};
}

export function newestScorerForecast(saved:Forecast|null,live:Forecast|null) {
  if (!saved) return live;
  if (!live || saved.teams.some(t=>t.reason)) return saved;
  return Date.parse(live.generatedAt)>Date.parse(saved.generatedAt) ? live : saved;
}
