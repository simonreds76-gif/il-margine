"use client";

import { Suspense, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";
import PlayerPortrait from "@/components/PlayerPortrait";
import type { ResearchClubMatch, ResearchMetric, ResearchPlayer, ResearchPlayerMatch } from "@/lib/football-research";
import PlayerEvidence from "./PlayerEvidence";
import AppearanceRole from "@/components/fair-odds-lab/AppearanceRole";
import StatCatalog from "./StatCatalog";
import { PlayerPicker } from "@/components/football-atlas/PlayerPicker";
import { CompetitionPicker } from "@/components/football-atlas/CompetitionPicker";
import styles from "./club.module.css";

type ClubMatch = ResearchClubMatch & { competition: string };
type PlayerMatch = ResearchPlayerMatch & { competition: string };
type Player = Pick<ResearchPlayer, "slug" | "name" | "position"> & { matches: PlayerMatch[]; cupMatches: PlayerMatch[]; domestic: boolean; image: string | null };
type Venue = "all" | "home" | "away";
type Props = { clubName: string; league: string; matches: ClubMatch[]; cupMatches: ClubMatch[]; players: Player[]; playerMetrics: ResearchMetric[]; clubMetrics: ResearchMetric[]; pitch: ReactNode };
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
function selectPlayer(slug: string) {
  const url = new URL(window.location.href);
  if (slug) url.searchParams.set("player", slug); else url.searchParams.delete("player");
  url.hash = "players";
  window.history.pushState(null, "", url);
}

type PlayerFormProps = { players: Player[]; venue: Venue; fixtureCount: number; catalog: ResearchMetric[]; competitionLabel: string };

function PlayerForm({ players, venue, fixtureCount, catalog, competitionLabel, slug }: PlayerFormProps & { slug: string }) {
  const eligible = (player: Player) => player.matches.filter(m => venue === "all" || m.venue === venue);
  const options = players.map(player => ({ player, rows: newestFirst(eligible(player)) }));
  const withForm = options.filter(({ rows }) => rows.length > 0);
  const matchesWithPlayerLogs = new Set(withForm.flatMap(({ rows }) => rows.map(m => [m.date.slice(0,10), m.opponent, m.competition].join("/")))).size;
  const contributors = withForm.map(({ player, rows }) => {
    const covered = rows.filter(m => m.goals !== null && m.assists !== null);
    const goals = covered.reduce((sum, m) => sum + (m.goals ?? 0), 0);
    const assists = covered.reduce((sum, m) => sum + (m.assists ?? 0), 0);
    return { player, appearances: covered.length, goals, assists };
  }).filter(p => p.goals + p.assists > 0)
    .sort((a, b) => (b.goals + b.assists) - (a.goals + a.assists) || b.goals - a.goals || a.player.name.localeCompare(b.player.name))
    .slice(0, 3);
  // Only a player named in the address is opened. Nobody is chosen on the reader's behalf.
  const chosen = options.find(({ player }) => player.slug === slug);
  return <section id="players" className={styles.panel}>
    <div className={styles.sectionHead}><div><h2>Player stats</h2>
      <p>{competitionLabel} · {labels[venue]} · Player logs for {matchesWithPlayerLogs} of {fixtureCount} recorded club fixtures</p></div></div>
    {options.length > 0 && <div className={styles.picker}><PlayerPicker caption="Choose a player" label="Choose a player" value={chosen?.player.slug ?? ""} onChange={selectPlayer}
      options={[{value:"",name:"Choose a player"},...options.map(({player,rows}) => ({value:player.slug,name:player.name,image:player.image,detail:rows.length ? undefined : "No match log in "+competitionLabel}))]}/></div>}
    {!chosen && options.length > 0 && <p className={styles.empty} aria-live="polite">Choose a player to open their {competitionLabel} record.</p>}
    {chosen ? <>
      <div aria-live="polite" className={styles.playerIdentity}>
        <PlayerPortrait name={chosen.player.name} src={chosen.player.image} size={52}/>
        <div><h3>{chosen.player.name}</h3>
        <p>{[chosen.player.position, `${chosen.rows.length} recorded appearance${chosen.rows.length === 1 ? "" : "s"}`,
          `${chosen.rows.reduce((n, m) => n + m.minutes, 0)} min`].filter(Boolean).join(" · ")}</p></div>
      </div>
      {/* With no rows in this scope there is nothing to total; an empty record must not read as zeros. */}
      {chosen.rows.length > 0 && <PlayerEvidence matches={chosen.rows} position={chosen.player.position} />}
      {chosen.rows.length > 0 && <StatCatalog catalog={catalog} rows={chosen.rows} kind="player" keeper={chosen.player.position === "Goalkeeper"} />}
      {chosen.rows.length ? <>
        <h4 className={styles.logTitle}>Appearance log</h4>
        <p className={styles.tableHint}>Scroll sideways for more stats →</p>
        <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Player appearance log">
          <table><caption className={styles.srOnly}>Recorded player appearances, latest first</caption><thead><tr>
            <th>Opponent</th><th>Min / role</th><th>Shots</th><th>On target</th><th>Assists</th><th>Goals</th><th>xG</th>
          </tr></thead><tbody>{chosen.rows.map(m => <tr key={m.date + m.opponent}>
            <th scope="row">{m.opponent}<small>{dateLabel(m.date)} · {labels[m.venue]} · {m.competition}</small></th><td>{m.minutes}<AppearanceRole started={m.started}/></td>
            <td>{m.shots ?? "—"}</td><td>{m.onTarget ?? "—"}</td><td>{m.assists ?? "—"}</td><td>{m.goals ?? "—"}</td>
            <td>{m.xg?.toFixed(2) ?? "—"}</td></tr>)}</tbody></table>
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
      </> : <p className={styles.empty}>No recorded {competitionLabel} appearances for {chosen.player.name}{venue === "all" ? "" : " at this venue"}. Nothing from another competition is shown in its place.</p>}
    </> : options.length === 0 && <p className={styles.empty}>A roster is unavailable for this club.</p>}
    {contributors.length > 0 && <div className={styles.leaders}>
      <h3>Goal contributors in recorded appearances</h3>
      <div>{contributors.map(({ player, appearances, goals, assists }) => <button key={player.slug} type="button"
        aria-pressed={chosen?.player.slug === player.slug} onClick={() => {selectPlayer(player.slug); document.getElementById("players")?.scrollIntoView();}}>
        <b>{player.name}</b><span>{goals}G · {assists}A · {appearances} {appearances === 1 ? "appearance" : "appearances"}</span>
      </button>)}</div>
    </div>}
  </section>;
}

const clubStats = {
  gf: "Goals for", ga: "Goals against", shots: "Shots", onTarget: "Shots on target", xg: "Expected goals for",
  xga: "Expected goals against", corners: "Corners", fouls: "Fouls committed", saves: "Saves",
} as const;

function competitionRows<T extends {competition: string}>(domestic: T[], cups: T[], selected: string, league: string): T[] {
  if (selected === league) return domestic;
  return selected === "all" ? [...domestic, ...cups] : cups.filter(m => m.competition === selected);
}

const filterEvent = "club-research-filters";
function subscribeFilters(listener:()=>void) {
  window.addEventListener(filterEvent,listener);
  window.addEventListener("popstate",listener);
  return ()=>{window.removeEventListener(filterEvent,listener);window.removeEventListener("popstate",listener);};
}
function NotifyFilterNavigation() {
  const search=useSearchParams().toString();
  useEffect(()=>{window.dispatchEvent(new Event(filterEvent));},[search]);
  return null;
}
export default function ClubForm(props: Props) {
  const search=useSyncExternalStore(subscribeFilters,()=>window.location.search,()=>"");
  const query=new URLSearchParams(search);
  return <><Suspense fallback={null}><NotifyFilterNavigation/></Suspense>
    <ClubBody {...props} competitionQuery={query.get("competition") ?? ""} playerSlug={query.get("player") ?? ""}/></>;
}

function ClubBody({ clubName, league, matches, cupMatches, players, clubMetrics, playerMetrics, pitch,
  competitionQuery, playerSlug }: Props & { competitionQuery: string; playerSlug: string }) {
  const [venue, setVenue] = useState<Venue>("all");
  const [showAll, setShowAll] = useState(false);
  const cupNames = [...new Set(cupMatches.map(m => m.competition))].sort();
  // A club on its own opens on its domestic league. All covered competitions is an opt-in, and a cup named
  // in the address is honoured even when we hold no cup rows, so it is never answered with league data.
  const defaultCompetition = league;
  const competition = competitionQuery === "all" || cupNames.includes(competitionQuery) ? competitionQuery
    : competitionQuery && competitionQuery !== league ? competitionQuery : defaultCompetition;
  const competitionLabel = competition === "all" ? "All covered competitions" : competition;
  const pickerCups = cupNames.includes(competition) || competition === league || competition === "all" ? cupNames : [...cupNames, competition].sort();
  const rows = newestFirst(competitionRows(matches,cupMatches,competition,league).filter(m => venue === "all" || m.venue === venue));
  // The player named in the address stays selected in every scope; an empty scope says so instead of switching player.
  const roster = players.map(p => ({...p, matches: competitionRows(p.matches,p.cupMatches,competition,league)}))
    .filter(p => p.slug === playerSlug || (competition === league ? p.domestic : (competition === "all" || p.matches.length > 0)));
  function changeCompetition(next: string) {
    const url = new URL(window.location.href);
    if (next === defaultCompetition) url.searchParams.delete("competition");
    else url.searchParams.set("competition", next);
    window.history.pushState(null, "", url);
    setShowAll(false);
  }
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
    <div className={styles.clubBoard}>
    <section id="club-lineup" className={styles.tactics}>
      <h2>Tactical lineup</h2>
      {pitch}
      <p className={styles.noLineup}>A saved starting lineup is unavailable for this club.</p>
    </section>
    <section id="club-form" className={styles.form}>
      <div className={styles.sectionHead}>
        <div><h2>Club form</h2><p aria-live="polite">{rows.length} recorded {rows.length === 1 ? "match" : "matches"}
          {rows.length > 0 && <> · {dateLabel(rows[rows.length - 1].date)} – {dateLabel(rows[0].date)}</>}</p></div>
        <div className={styles.scopeControls}>{pickerCups.length > 0 && <CompetitionPicker label="Competition" league={league}
          leagueValue={league} cups={pickerCups} value={competition} onChange={changeCompetition} />}
        <div><span className={styles.venueCaption}>Venue</span><div className={styles.switcher} role="group" aria-label="Filter club and player records by venue">
          {(Object.keys(labels) as Venue[]).map(v => <button key={v} type="button" aria-pressed={venue === v} onClick={() => setVenue(v)}>{labels[v]}</button>)}
        </div></div></div>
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
      {rows.length > 0 && <details className={styles.breakdown}><summary>Team statistics <span>{rows.length} matches</span></summary>
        <div className={styles.statBreakdown} tabIndex={0} role="region" aria-label="Team statistics and match coverage">
          <table><thead><tr><th>Statistic</th><th>Total</th><th>Per match</th><th>Matches</th></tr></thead>
            <tbody>{(Object.keys(clubStats) as (keyof typeof clubStats)[]).map(key => {
              const sample = rows.filter(m => typeof m[key] === "number");
              const total = sample.reduce((n, m) => n + (m[key] ?? 0), 0);
              return <tr key={key}><th scope="row">{clubStats[key]}</th>
                <td>{sample.length ? total.toLocaleString("en-GB", {maximumFractionDigits: 2}) : "—"}</td>
                <td>{sample.length ? (total / sample.length).toFixed(2) : "—"}</td><td>{sample.length}/{rows.length}</td></tr>;
            })}</tbody>
          </table>
        </div>
      </details>}
      <StatCatalog kind="club" catalog={clubMetrics} rows={rows} />
    </section>
    </div>
    <PlayerForm players={roster} venue={venue} fixtureCount={rows.length} catalog={playerMetrics}
      competitionLabel={competitionLabel} slug={playerSlug}/>
    <section id="results" className={styles.panel}>
      <div className={styles.sectionHead}><div><h2>Match log</h2><p>{competitionLabel} · {clubName} score first</p></div><span className={styles.count}>{rows.length} results</span></div>
      {rows.length > 0 && <p className={styles.tableHint}>Scroll sideways for more stats →</p>}
      {rows.length ? <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Club match log">
        <table><caption className={styles.srOnly}>{competitionLabel} results and attacking statistics</caption><thead><tr>
          <th>Date</th><th>Opponent</th><th>Score</th><th>xG for</th><th>xG against</th><th>Shots</th><th>On target</th>
        </tr></thead><tbody>{shown.map(m => <tr key={m.date + m.opponent}><td>{dateLabel(m.date)}</td>
          <th scope="row">{m.opponent}<small>{labels[m.venue]} · {m.competition}</small></th><td><span className={styles.score}><ResultMark match={m} /><b>{m.gf}–{m.ga}</b></span></td>
          <td>{m.xg?.toFixed(2) ?? "—"}</td><td>{m.xga?.toFixed(2) ?? "—"}</td><td>{m.shots ?? "—"}</td><td>{m.onTarget ?? "—"}</td></tr>)}</tbody></table>
      </div> : <p className={styles.empty}>No results in this selection.</p>}
      {rows.length > 5 && <button className={styles.expand} type="button" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
        {showAll ? "Show latest five" : `Show all ${rows.length} matches`}
      </button>}
      {rows.length > 0 && <p className={styles.note}>xG measures expected goals. A dash marks an unavailable statistic.</p>}
    </section>
  </>;
}
