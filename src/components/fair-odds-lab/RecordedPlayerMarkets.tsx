"use client";

import { useId, useState } from "react";
import type { FixturePlayer } from "@/lib/fixture-research";
import { lineHistory, marketGroups, researchDate } from "./research-market";
import { ukFootballBookLogo } from "@/lib/football-uk-prices";
import "./recorded-player-markets.css";

export function RecordedPlayerMarkets({ player }: { player: FixturePlayer }) {
  const groups = marketGroups(player.offers);
  const [selected, setSelected] = useState("");
  const group = groups.find(g => g.key === selected) ?? groups[0];
  const id = useId();
  if (!group) return <section className="rp-markets"><h3>UK bookmaker odds</h3><p>No UK price recorded for this player in this fixture.</p></section>;
  const history = lineHistory(player.matches, group.rows[0]);
  return <section className="rp-markets" aria-labelledby={id}>
    <header><h3 id={id}>UK bookmaker odds</h3>
      {groups.length > 1 && <label>Market <select aria-label="Player market" value={group.key} onChange={e => setSelected(e.target.value)}>
        {groups.map(g => <option key={g.key} value={g.key}>{g.label}</option>)}</select></label>}</header>
    <div className="rp-line"><strong>{group.label}</strong><span>{group.rows.length} {group.rows.length === 1 ? "bookmaker" : "bookmakers"}</span></div>
    <table><thead><tr><th scope="col">Bookmaker</th><th scope="col">Recorded odds</th><th scope="col">Checked · UK</th></tr></thead>
      <tbody>{group.rows.map(q => <tr key={q.bookmaker}><th scope="row"><span className="rp-book">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={ukFootballBookLogo(q.bookmaker)!} alt="" width={48} height={24} loading="lazy" />
        <span>{q.bookmaker}</span></span></th>
        <td className={group.rows.length > 1 && q.decimal === group.rows[0].decimal ? "rp-best" : undefined}>{q.decimal.toFixed(2)}{group.rows.length > 1 && q.decimal === group.rows[0].decimal && <small> Best</small>}</td>
        <td><time dateTime={q.capturedAt}>{researchDate(q.capturedAt, true)}</time></td></tr>)}</tbody></table>
    {history && <p className="rp-history">Cleared in <strong>{history.hit} of {history.count}</strong> covered league appearances · {player.matches.length} appearances logged.</p>}
    <p>Prices can move after the check. Match history covers appearances with the relevant stat recorded.</p>
  </section>;
}
