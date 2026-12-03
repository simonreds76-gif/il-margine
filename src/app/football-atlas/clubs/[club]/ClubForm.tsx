"use client";

import { useState, useSyncExternalStore } from "react";
import type { ResearchClubMatch, ResearchPlayer } from "@/lib/football-research";
import styles from "./club.module.css";

type Player = Pick<ResearchPlayer, "slug" | "name" | "position" | "matches">;
type Venue = "all" | "home" | "away";
type Props = { clubName: string; matches: ResearchClubMatch[]; players: Player[] };
const labels: Record<Venue, string> = { all: "All venues", home: "Home", away: "Away" };
const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "Europe/London" });

function dateLabel(date: string) {
  return day.format(new Date(date));
}
function newestFirst<T extends { date: string }>(matches: T[]) {
  return [...matches].sort((a, b) => b.date.localeCompare(a.date));
}
function result(match: ResearchClubMatch) {
  if (match.gf > match.ga) return "Win";
  return match.gf < match.ga ? "Loss" : "Draw";
}
function ResultMark({ match }: { match: ResearchClubMatch }) {
  const outcome = result(match);
  return <span className={styles.result} data-outcome={outcome} aria-label={outcome} title={outcome}>{outcome[0]}</span>;
}
function listenToUrl(callback: () => void) {
  window.addEventListener("popstate", callback);
  return () => window.removeEventListener("popstate", callback);
}
function selectedPlayerSlug() {
  return new URLSearchParams(window.location.search).get("player") ?? "";
}
function selectPlayer(slug: string) {
  const url = new URL(window.location.href);
  url.searchParams.set("player", slug);
  url.hash = "players";
  window.history.pushState(null, "", url);
  window.dispatchEvent(new Event("popstate"));
}

function PlayerForm({ players, venue }: { players: Player[]; venue: Venue }) {
  const slug = useSyncExternalStore(listenToUrl, selectedPlayerSlug, () => "");
  const eligible = (player: Player) => player.matches.filter(m => venue === "all" || m.venue === venue);
  const options = players.map(player => ({ player, rows: newestFirst(eligible(player)) }));
  const withForm = options.filter(({ rows }) => rows.length > 0);
  const contributors = withForm.map(({ player, rows }) => {
    const covered = rows.filter(m => m.goals !== null && m.assists !== null);
    const goals = covered.reduce((sum, m) => sum + (m.goals ?? 0), 0);
    const assists = covered.reduce((sum, m) => sum + (m.assists ?? 0), 0);
    return { player, appearances: covered.length, goals, assists };
  }).filter(p => p.goals + p.assists > 0)
    .sort((a, b) => (b.goals + b.assists) - (a.goals + a.assists) || b.goals - a.goals || a.player.name.localeCompare(b.player.name))
    .slice(0, 3);
  const chosen = options.find(({ player }) => player.slug === slug) ??
    withForm[0] ?? options[0];
  return <section id="players" className={styles.panel}>
    <div className={styles.sectionHead}><div><h2>Player form</h2>
      <p>{withForm.length} of {players.length} listed players have recorded appearances · {labels[venue]}</p></div></div>
    {chosen ? <>
      {contributors.length > 0 && <div className={styles.leaders}>
        <h3>Goal contributors in recorded appearances</h3>
        <div>{contributors.map(({ player, appearances, goals, assists }) => <button key={player.slug} type="button"
          aria-pressed={chosen.player.slug === player.slug} onClick={() => selectPlayer(player.slug)}>
          <b>{player.name}</b><span>{goals}G · {assists}A · {appearances} {appearances === 1 ? "appearance" : "appearances"}</span>
        </button>)}</div>
      </div>}
      <label className={styles.picker}>Player
        <select value={chosen.player.slug} onChange={e => selectPlayer(e.target.value)}>
          {options.map(({ player, rows }) => <option key={player.slug} value={player.slug}>
            {player.name}{rows.length === 0 ? " · no match log" : ""}
          </option>)}
        </select>
      </label>
      <div aria-live="polite" className={styles.playerTitle}>
        <h3>{chosen.player.name}</h3>
        <p>{[chosen.player.position, `${chosen.rows.length} recorded appearance${chosen.rows.length === 1 ? "" : "s"}`,
          `${chosen.rows.reduce((n, m) => n + m.minutes, 0)} recorded min`].filter(Boolean).join(" · ")}</p>
      </div>
      {chosen.rows.length ? <>
        <p className={styles.tableHint}>Scroll sideways for more stats →</p>
        <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Player appearance log">
          <table><caption className={styles.srOnly}>Recorded player appearances, latest first</caption><thead><tr>
            <th>Date</th><th>Opponent</th><th>Role</th><th>Min</th><th>Goals</th><th>Assists</th><th>Shots</th><th>On target</th><th>xG</th>
          </tr></thead><tbody>{chosen.rows.map(m => <tr key={m.date + m.opponent}><td>{dateLabel(m.date)}</td>
            <th scope="row">{m.opponent}<small>{labels[m.venue]}</small></th><td>{m.started === null ? "—" : m.started ? "Start" : "Sub"}</td>
            <td>{m.minutes}</td><td>{m.goals ?? "—"}</td><td>{m.assists ?? "—"}</td><td>{m.shots ?? "—"}</td>
            <td>{m.onTarget ?? "—"}</td><td>{m.xg?.toFixed(2) ?? "—"}</td></tr>)}</tbody></table>
        </div>
        {chosen.rows.some(m => [m.tackles, m.fouls, m.foulsWon, m.saves].some(value => value !== null)) &&
          <details className={styles.more}><summary>Defending, fouls and saves</summary>
            <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Player defending and goalkeeping log">
              <table><thead><tr><th>Date</th><th>Opponent</th><th>Tackles</th><th>Fouls</th><th>Fouls won</th><th>Saves</th></tr></thead>
                <tbody>{chosen.rows.map(m => <tr key={m.date + m.opponent}><td>{dateLabel(m.date)}</td><th scope="row">{m.opponent}</th>
                  <td>{m.tackles ?? "—"}</td><td>{m.fouls ?? "—"}</td><td>{m.foulsWon ?? "—"}</td><td>{m.saves ?? "—"}</td></tr>)}</tbody>
              </table>
            </div>
          </details>}
        <p className={styles.note}>Appearances shown are the available player logs. A dash marks an unavailable statistic.</p>
      </> : <p className={styles.empty}>No player match log is available for {chosen.player.name} in this venue selection.</p>}
    </> : <p className={styles.empty}>A roster is unavailable for this club.</p>}
  </section>;
}

export default function ClubForm({ clubName, matches, players }: Props) {
  const [venue, setVenue] = useState<Venue>("all");
  const [showAll, setShowAll] = useState(false);
  const rows = newestFirst(matches.filter(m => venue === "all" || m.venue === venue));
  const wins = rows.filter(m => m.gf > m.ga).length;
  const draws = rows.filter(m => m.gf === m.ga).length;
  const gf = rows.reduce((n, m) => n + m.gf, 0);
  const ga = rows.reduce((n, m) => n + m.ga, 0);
  const xgRows = rows.filter(m => m.xg !== null && m.xga !== null);
  const perGame = (key: "xg" | "xga") => xgRows.length ?
    (xgRows.reduce((n, m) => n + (m[key] ?? 0), 0) / xgRows.length).toFixed(2) : "—";
  const lastFive = rows.slice(0, 5);
  const shown = showAll ? rows : lastFive;
  return <>
    <section id="club-form" className={styles.form}>
      <div className={styles.sectionHead}>
        <div><h2>Club form</h2><p aria-live="polite">{rows.length} recorded league {rows.length === 1 ? "match" : "matches"}
          {rows.length > 0 && <> · {dateLabel(rows[rows.length - 1].date)} – {dateLabel(rows[0].date)}</>}</p></div>
        <div className={styles.switcher} role="group" aria-label="Filter club and player records by venue">
          {(Object.keys(labels) as Venue[]).map(v => <button key={v} type="button" aria-pressed={venue === v} onClick={() => setVenue(v)}>{labels[v]}</button>)}
        </div>
      </div>
      {rows.length ? <div className={styles.overview}>
        <div className={styles.mainStat}><p>Win · Draw · Loss</p><strong>{wins}<i>/</i>{draws}<i>/</i>{rows.length - wins - draws}</strong>
          <div className={styles.formStrip} aria-label="Recent results, latest first">
            {lastFive.map(m => <span key={m.date + m.opponent} title={`${dateLabel(m.date)} · ${m.opponent} · ${m.gf}–${m.ga}`}><ResultMark match={m} /></span>)}
            <small>Latest first</small>
          </div>
        </div>
        <div className={styles.stat}><p>Goals for / against</p><strong>{gf} <i>/</i> {ga}</strong><small>{rows.filter(m => m.ga === 0).length} clean sheets in {rows.length} matches</small></div>
        <div className={styles.stat}><p>xG for / against</p><strong>{perGame("xg")} <i>/</i> {perGame("xga")}</strong><small>Per match · {xgRows.length}/{rows.length} with both xG values</small></div>
      </div> : <p className={styles.empty}>No recorded matches in this venue selection.</p>}
    </section>
    <section id="results" className={styles.panel}>
      <div className={styles.sectionHead}><div><h2>Match log</h2><p>{clubName} score first · Latest fixture first</p></div><span className={styles.count}>{rows.length} results</span></div>
      {rows.length > 0 && <p className={styles.tableHint}>Scroll sideways for more stats →</p>}
      {rows.length ? <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Club league match log">
        <table><caption className={styles.srOnly}>League results and attacking statistics</caption><thead><tr>
          <th>Date</th><th>Opponent</th><th>Score</th><th>xG for</th><th>xG against</th><th>Shots</th><th>On target</th>
        </tr></thead><tbody>{shown.map(m => <tr key={m.date + m.opponent}><td>{dateLabel(m.date)}</td>
          <th scope="row">{m.opponent}<small>{labels[m.venue]}</small></th><td><span className={styles.score}><ResultMark match={m} /><b>{m.gf}–{m.ga}</b></span></td>
          <td>{m.xg?.toFixed(2) ?? "—"}</td><td>{m.xga?.toFixed(2) ?? "—"}</td><td>{m.shots ?? "—"}</td><td>{m.onTarget ?? "—"}</td></tr>)}</tbody></table>
      </div> : <p className={styles.empty}>No results in this selection.</p>}
      {rows.length > 5 && <button className={styles.expand} type="button" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
        {showAll ? "Show latest five" : `Show all ${rows.length} matches`}
      </button>}
      {rows.length > 0 && <p className={styles.note}>xG measures expected goals. A dash marks an unavailable statistic.</p>}
    </section>
    <PlayerForm players={players} venue={venue}/>
  </>;
}
