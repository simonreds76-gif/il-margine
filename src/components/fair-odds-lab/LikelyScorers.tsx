import PlayerPortrait from "@/components/PlayerPortrait";
import { ukFootballBookLogo, ukFootballBookName } from "@/lib/football-uk-prices";
import type { LabFixture, LabPlayer, LabTeam } from "./daily-board-data";
import { BookMark } from "./PitchOdds";

type Row = { f: LabFixture; team: LabTeam; side: number; p: LabPlayer; a: { displayFair?: number | null; quote?: { bookmaker: string; decimal: number } | null } };

/** The ten shortest fair odds. No value figure here on purpose: the list says who is likely to score, nothing more. */
export function mostLikely<T extends Pick<Row, "p"> & { a: { displayFair?: number | null } }>(rows: T[], limit = 10): T[] {
  return rows.filter(row => row.a.displayFair != null).sort((x, y) => x.a.displayFair! - y.a.displayFair! || x.p.name.localeCompare(y.p.name)).slice(0, limit);
}

export function LikelyScorers({ rows, when, where, dateName, clock, open }: {
  rows: Row[]; when: string; where: string | null; dateName: (date: string) => string; clock: (time: string) => string; open: (fixture: LabFixture, side: number, name: string) => void;
}) {
  if (!rows.length) return null;
  return <section id="lab-likely" className="lb-check-section" aria-labelledby="lab-likely-title">
    <header><h2 id="lab-likely-title">Most likely goalscorers {where ? `in the ${where} ` : ""}{when}</h2>
      <p>Ranked by our own chance of each starter scoring at any time, with the best UK odds next to it. This is a ranking, not a list of tips.</p></header>
    <ol className="lb-likely">{rows.map(({ f, side, p, a }, i) => <li key={f.id + side + p.id}>
      <button type="button" onClick={() => open(f, side, p.name)}>
        <span className="lb-likely-rank">{i + 1}</span>
        <span className="lb-likely-face"><PlayerPortrait name={p.name} src={p.image} size={44} /></span>
        <span className="lb-above-who"><b>{p.name}</b><small>{f.teams[0].name} v {f.teams[1].name}, {dateName(f.date)} {clock(f.kickoffUtc)}</small></span>
        <span className="lb-likely-chance"><b>{Math.round(100 / a.displayFair!)}%</b><small>fair {a.displayFair!.toFixed(2)}</small></span>
        <span className="lb-above-price">{a.quote ? <><BookMark bookName={ukFootballBookName(a.quote.bookmaker)} logo={ukFootballBookLogo(a.quote.bookmaker)} /><b>{a.quote.decimal.toFixed(2)}</b></> : <small>No odds yet</small>}</span>
      </button></li>)}</ol>
  </section>;
}
