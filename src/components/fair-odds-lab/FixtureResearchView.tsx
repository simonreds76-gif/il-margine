"use client";

import Link from "next/link";
import Image from "next/image";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { FixtureResearch, FixturePlayer } from "@/lib/fixture-research";
import type { ResearchMetric,ResearchPlayerMatch } from "@/lib/football-research";
import StatCatalog from "@/app/football-atlas/clubs/[club]/StatCatalog";
import { PlayerPicker } from "@/components/football-atlas/PlayerPicker";
import { CompetitionPicker } from "@/components/football-atlas/CompetitionPicker";
import { ClubCrest } from "./ClubCrest";
import { RecordedPlayerMarkets } from "./RecordedPlayerMarkets";
import { useScorerClock } from "./ScorerPricingClock";
import { evTone, isScorerKeeper, reviewEvPercent, scorerComparison, scorerVerdict, signedMetric } from "./scorer-comparison";
import { ukFootballBookName } from "@/lib/football-uk-prices";
import { FixturePitch, PitchKey } from "./TacticalPitch";
import { PenaltyPanel } from "./PenaltyPanel";
import AppearanceRole from "./AppearanceRole";
import { researchDate } from "./research-market";
import "./FixtureResearchView.css";

type Team = FixtureResearch["teams"][number];
type Metric = "shots" | "onTarget" | "goals" | "xg" | "priorSeriesXg" | "fouls" | "foulsWon" | "tackles" | "saves";
const labels: Record<Metric, string> = {
  shots: "Shots", onTarget: "Shots on target", goals: "Goals", xg: "Expected goals", fouls: "Fouls committed",
  foulsWon: "Fouls won", tackles: "Tackles", saves: "Saves", priorSeriesXg: "xG · earlier series",
};
const outfield: Metric[] = ["shots", "onTarget", "goals", "xg", "priorSeriesXg", "foulsWon", "fouls", "tackles"];

function measure(matches: ResearchPlayerMatch[], key: Metric) {
  const eligible = matches.filter(m => m.minutes > 0 && typeof m[key] === "number" && Number.isFinite(m[key]));
  const minutes = eligible.reduce((a, m) => a + m.minutes, 0);
  const total = eligible.reduce((a, m) => a + (m[key] ?? 0), 0);
  return { n: eligible.length, mins: minutes, total, rate: minutes ? 90 * total / minutes : null };
}

type ScopedAppearance = ResearchPlayerMatch & {competition?:string};
/** "league" is the club's domestic league, "all" is the opt-in, anything else is one cup by name. No scope borrows another's rows. */
function appearances(player:FixturePlayer, competition:string): ScopedAppearance[] {
  if (competition==="league") return player.matches;
  const cups:ScopedAppearance[] = player.cupMatches ?? [];
  if (competition==="all") return [...player.matches,...cups].sort((a,b)=>b.date.localeCompare(a.date));
  return cups.filter(m=>m.competition===competition);
}

/** Only a name in the address opens a player. -1 means the reader has not chosen one. */
function initialIndex(team: Team, name?: string | null) {
  return name ? team.players.findIndex(p => p.name === name) : -1;
}

function formKey(side: number, index: number) { return side + "/" + index; }

function PlayerFrame({ sheet, close, children }: { sheet: boolean; close: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (!sheet || !dialog.current) return;
    const el = dialog.current;
    el.showModal();
    closeRef.current?.focus();
    return () => { if (el.open) el.close(); };
  }, [sheet]);
  if (!sheet) return <section className="card matchday__profile" aria-labelledby="frv-profile-heading">{children}</section>;
  return <dialog ref={dialog} className="card player-sheet" aria-labelledby="frv-profile-heading"
    data-expanded={expanded} onCancel={event => {event.preventDefault(); close();}}
    onClick={event => {if(event.target === dialog.current) {
      const box = dialog.current.getBoundingClientRect();
      if (event.clientY < box.top || event.clientX < box.left || event.clientX > box.right || event.clientY > box.bottom) close();
    }}}>
    <div className="sheet-tools"><button type="button" onClick={() => setExpanded(!expanded)}>{expanded ? "Reduce" : "Expand"}</button>
      <button ref={closeRef} type="button" aria-label="Close player profile" onClick={close}>Close ×</button></div>
    {children}
  </dialog>;
}

function Portrait({ player }: { player: FixturePlayer }) {
  const initials = player.name.split(/\s+/).filter(Boolean).map(w => w[0]).filter((_,i,all) => i === 0 || i === all.length-1).join("");
  return player.image ? <Image unoptimized width={42} height={42} src={player.image} alt="" /> : <span className="shirt-initials">{player.number ?? initials}</span>;
}

function Stats({ player, peer, data, competition, scopeName, catalog,venue }: { player: FixturePlayer; peer?: FixturePlayer; data: FixtureResearch; competition:string; scopeName:string; catalog:ResearchMetric[]; venue:string }) {
  const filter = (p: FixturePlayer) => appearances(p,competition).filter(m => venue === "all" || m.venue === venue);
  const matches = filter(player);
  const keys: Metric[] = player.role?.toLowerCase().match(/goalkeep|^gk$|^g$/) ? ["saves", "fouls", "tackles"] : outfield;
  const minutes = matches.reduce((sum, m) => sum + m.minutes, 0);
  return <div className="block">
    <div className="stat-heading"><h3>{peer ? "Player comparison" : scopeName + " form"}</h3></div>
    <p className="hint">{scopeName} · {data.season} · {matches.length} recorded {matches.length === 1 ? "appearance" : "appearances"} · {minutes.toLocaleString("en-GB")} minutes</p>
    {matches.length > 0 || peer ? <table className="stats"><thead><tr><th scope="col">Stat</th>
      {peer ? <><th scope="col">{player.name}<small>Per 90 · sample</small></th><th scope="col">{peer.name}<small>Per 90 · sample</small></th></> :
        <><th scope="col">Total</th><th scope="col">Per 90</th><th scope="col">Sample</th></>}</tr></thead>
      <tbody>{keys.map(k => {
        const a = measure(matches,k);
        const b = peer ? measure(filter(peer),k) : null;
        const value = (v: typeof a) => <>{v.rate?.toFixed(2) ?? "—"}<small>{v.n} apps · {v.mins} min</small></>;
        return <tr key={k}><th scope="row">{labels[k]}</th>{b ? <><td>{value(a)}</td><td>{value(b)}</td></> :
          <><td>{a.n ? k === "xg" || k === "priorSeriesXg" ? a.total.toFixed(2) : a.total : "—"}</td><td>{a.rate?.toFixed(2) ?? "—"}</td>
            <td>{a.n} apps<small>{a.mins} min</small></td></>}</tr>;
      })}</tbody></table> : <p className="hint scope-empty">No recorded {scopeName} appearances for {player.name} in our archive. Nothing from another competition is shown in its place{competition !== "all" ? "; choose All covered competitions to see everything we hold" : ""}.</p>}
    {matches.length > 0 && <details><summary>Match log <span>{matches.length}</span></summary>
      <table className="stats"><thead><tr><th scope="col">Opponent</th><th scope="col">Min / role</th><th scope="col">{keys[0] === "saves" ? "Saves" : "Shots"}</th>{keys[0] !== "saves" && <th scope="col"><abbr title="Shots on target">SOT</abbr></th>}<th scope="col">xG</th></tr></thead>
        <tbody>{matches.map(m => <tr key={m.date + m.opponent}><th scope="row">{m.opponent}<small>{researchDate(m.date)} · {m.venue}{competition!=="league" && " · "+(m.competition??scopeName)}</small></th>
          <td>{m.minutes}<AppearanceRole started={m.started}/></td><td>{(keys[0] === "saves" ? m.saves : m.shots) ?? "—"}</td>{keys[0] !== "saves" && <td className="sot">{m.onTarget ?? "—"}</td>}<td>{m.xg?.toFixed(2) ?? "—"}</td></tr>)}</tbody></table>
    </details>}
    {!peer && matches.length > 0 && <StatCatalog kind="player" catalog={catalog} rows={matches} keeper={keys[0]==="saves"}/>}
  </div>;
}

export default function FixtureResearchView({ data, initialSide, initialPlayer, initialCompetition, catalog }: { data: FixtureResearch; initialSide: 0|1; initialPlayer?: string; initialCompetition?: string; catalog:ResearchMetric[] }) {
  const [side, setSide] = useState<number>(initialSide);
  const [index,setIndex] = useState(() => initialIndex(data.teams[initialSide], initialPlayer));
  const [compare,setCompare] = useState("");
  // null follows the fixture's own competition. A value is the reader's explicit choice and travels in the address.
  const [chosenScope,setChosenScope] = useState<string|null>(initialCompetition || null);
  const [venue,setVenue]=useState("all");
  // A name asked for in the address that this XI does not contain. Cleared by any explicit choice.
  const [requested,setRequested] = useState<string|null>(initialPlayer ?? null);
  const [sheet,setSheet] = useState(false);
  const opener = useRef<HTMLElement|null>(null);
  const panel = useRef<HTMLHeadingElement>(null);
  const team = data.teams[side], player = index >= 0 ? team.players[index] : undefined;
  const pricingTime = useScorerClock();
  const pricing = player && pricingTime && !isScorerKeeper(player.role) ? scorerComparison(player, pricingTime) : null;
  const verdict = pricing && scorerVerdict(pricing);
  const showMarkets = player && (!isScorerKeeper(player.role) || player.offers.length > 0);
  const all = data.teams.flatMap((t,s) => t.players.map((p,i) => ({ key: formKey(s,i), p, club: t.name })));
  const peer = all.find(option => option.key === compare && option.key !== formKey(side,index));
  const competition = chosenScope ?? data.scope;
  const cups = [...new Set([...(player?.cupMatches ?? []),...(peer?.p.cupMatches ?? [])].map(match=>match.competition)
    .concat([data.scope,competition].filter(name => name !== "league" && name !== "all")))].sort();
  const scopeName = competition === "league" ? team.league : competition === "all" ? "All covered competitions" : competition;
  function address(change:(url:URL)=>void) {
    const url = new URL(window.location.href);
    change(url);
    if (url.href !== window.location.href) window.history.pushState(null, "", url);
  }
  function show(s:number, i:number, scroll:boolean) {
    setSide(s); setIndex(i); setCompare(""); setRequested(null);
    address(url => {
      url.searchParams.set("side", String(s));
      if (data.teams[s].players[i]) url.searchParams.set("player", data.teams[s].players[i].name);
      else url.searchParams.delete("player");
    });
    if (i < 0) setSheet(false);
    else if (scroll && window.matchMedia("(max-width: 760px)").matches) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setSheet(true);
    } else if (scroll) {
      requestAnimationFrame(() => {panel.current?.scrollIntoView({block:"center"});panel.current?.focus({preventScroll:true});});
    }
  }
  function scopeTo(next:string) {
    setChosenScope(next === data.scope ? null : next);
    address(url => { if (next === data.scope) url.searchParams.delete("competition"); else url.searchParams.set("competition", next); });
  }
  // A link that names a player opens on that player's stats, not on the line-up above them:
  // the sheet on a phone, the profile scrolled into view on a wider screen.
  const arrivedOnPlayer = useRef(initialIndex(data.teams[initialSide], initialPlayer) >= 0);
  useEffect(() => {
    if (!arrivedOnPlayer.current) return;
    if (window.matchMedia("(max-width: 760px)").matches) { setSheet(true); return; }
    const frame = requestAnimationFrame(() => {
      (panel.current?.closest("section") ?? panel.current)?.scrollIntoView({block:"start"});
      panel.current?.focus({preventScroll:true});
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  useEffect(() => {
    const restore = () => { const url = new URL(window.location.href); const s = url.searchParams.get("side") === "1" ? 1 : 0;
      setSide(s); setIndex(initialIndex(data.teams[s],url.searchParams.get("player"))); setCompare(""); setSheet(false);
      setChosenScope(url.searchParams.get("competition") || null); setRequested(url.searchParams.get("player")); };
    window.addEventListener("popstate",restore); return () => window.removeEventListener("popstate",restore);
  },[data]);
  const lineup = data.status === "confirmed" ? "confirmed" : "expected";
  const choices = [{value:"",name:"Choose a player"},...all.map(o => ({value:o.key,name:o.p.name,image:o.p.image,detail:o.club}))];
  const choosePlayer = (key:string) => { const [s,i] = key ? key.split("/").map(Number) : [side,-1]; show(s,i,false); };
  // The club page opens on the same competition, stated explicitly so it cannot fall back to another one.
  const clubLink = (href:string) => href.replace("#", "&competition="+encodeURIComponent(competition === "league" ? team.league : competition)+"#");
  return <main className="frv"><div className="frv__main">
    <nav className="crumb" aria-label="Breadcrumb"><Link href="/fair-odds-lab" prefetch={false}>Fair Odds Lab</Link><span>/</span>Fixture research</nav>
    <div className="matchday"><header className="card matchday__fixture">
      <p className="eyebrow">{data.competition} <span>·</span> {researchDate(data.kickoff,true)} UK</p>
      <h1 className="fixture-title">{data.teams.map((t,s) => <span key={t.name}>{s === 1 && <i>v </i>}{t.name}</span>)}</h1>
      <div className="club-links">{data.teams.map(t => <div className="club-form-link" key={t.name}>
        <ClubCrest src={t.crest} name={t.name} size={44} eager/>
        <div>{t.clubHref ? <Link prefetch={false} href={t.clubHref} aria-label={t.name+" club profile"}>{t.name} <span aria-hidden="true">↗</span></Link> : <strong>{t.name}</strong>}
          {t.form.length > 0 && <ol aria-label={t.name + " last " + t.form.length + " league results, oldest first"}>{t.form.map(m => <li key={m.date}
            title={researchDate(m.date)+" · "+m.opponent+" · "+m.score} aria-label={m.result+" against "+m.opponent+", "+m.score} data-result={m.result}>{m.result}</li>)}</ol>}
        </div></div>)}</div>
      {data.archived && data.boardAt && <p className="hint">Fixture board saved {researchDate(data.boardAt,true)} UK</p>}
    </header>
    <section className="card matchday__lineup" id="tactical-lineup" aria-labelledby="frv-lineup-heading">
      <header className="stat-heading"><h2 id="frv-lineup-heading">Line-ups</h2><PitchKey/></header>
      <FixturePitch teams={data.teams} selected={player ? {side,name:player.name} : null} onPlayer={(s,name)=>show(s,data.teams[s].players.findIndex(p=>p.name===name),true)}/>
      <div className="penalty-pair">{data.teams.map(t => <PenaltyPanel key={t.name} club={t.name} penalty={t.penalty} lineup={lineup}/>)}</div>
    </section>
    <PlayerFrame sheet={sheet} close={() => {setSheet(false); requestAnimationFrame(() => opener.current?.focus({preventScroll:true}));}}>{player ? <>
      <div className="profile__head"><span className="profile__shirt"><Portrait player={player}/></span><div>
        <p className="eyebrow">{team.name}{player.role ? " · "+player.role : ""}</p><h2 id="frv-profile-heading" ref={panel} tabIndex={-1}>{player.name}</h2></div></div>
      {player.identityUnconfirmed ? <div className="identity-check"><p>Multiple records match this player at {team.name}. The individual history is awaiting identity confirmation.</p>
        {player.rosterHref && <Link className="to-club" href={player.rosterHref} prefetch={false}>View the club squad ↗</Link>}</div> : <>
      <div className="stat-scope"><PlayerPicker caption="Player" label="Choose a player" value={formKey(side,index)} onChange={choosePlayer} options={choices}/>
        {cups.length>0 && <CompetitionPicker label="Player competition" league={team.league}
        leagueValue="league" cups={cups} value={competition} onChange={scopeTo} />}
        <label>Venue <select value={venue} onChange={e => setVenue(e.target.value)} aria-label="Venue for player statistics">
          <option value="all">All venues</option><option value="home">Home</option><option value="away">Away</option></select></label></div>
      <div className="season-strip">{(player.role?.toLowerCase().match(/goalkeep|^gk$|^g$/) ? ["saves","fouls"] as const : ["shots","onTarget"] as const).map(key=>{
        const sample=measure(appearances(player,competition).filter(m=>venue==="all" || m.venue===venue),key);
        return <div key={key}><span>{labels[key]}</span><strong>{sample.n ? sample.total : "—"}</strong><small>{scopeName} · {sample.n} {sample.n===1?"appearance":"appearances"} · {sample.mins} min</small></div>;
      })}</div>
      <dl className="figures">{player.expectedMinutes != null && <div><dt>Expected minutes</dt><dd>{Math.round(player.expectedMinutes)}</dd></div>}
        {pricing?.quote && <div className="market-odds"><dt>{ukFootballBookName(pricing.quote.bookmaker)} · anytime</dt><dd>{pricing.quote.decimal.toFixed(2)}</dd></div>}
        {pricing && <div className="our-fair"><dt>Our fair</dt><dd>{pricing.displayFair?.toFixed(2) ?? "—"}</dd></div>}
        {pricing?.edge && <div data-tone={evTone(pricing.edge.ev)}><dt>Estimated EV</dt><dd>{pricing.edge.ev >= reviewEvPercent && "⚠ "}{signedMetric(pricing.edge.ev,"%")}</dd></div>}
        {verdict?.tier === "descriptive" && <div className="descriptive"><dt>Price gap · descriptive only</dt><dd>{signedMetric(verdict.gap,"%")}</dd></div>}
        {player.penaltyGuideHref && player.penaltyGuideRank && <div><dt>Penalty duty</dt><dd>
          <Link href={player.penaltyGuideHref} prefetch={false}>{player.penaltyGuideRank === 1 ? "Guide first choice" : `Highest listed taker in this XI · choice ${player.penaltyGuideRank}`} ↗</Link>
        </dd></div>}</dl>
      {pricing?.displayFair != null && <p className="hint">Scorer estimate if starting{player.fairAt ? " · "+researchDate(player.fairAt,true)+" UK" : ""}.</p>}
      {pricing?.reason && <p className="hint">Comparison held: {pricing.reason}.{verdict?.tier === "descriptive" && " The gap is arithmetic on the two numbers shown, not a current comparison."}</p>}
      {player.signal && <p className="hint">Published signal: {ukFootballBookName(player.signal.bookmaker)} {player.signal.decimal.toFixed(2)} against our fair {player.signal.fair.toFixed(2)}, issued {researchDate(player.signal.issuedAt,true)} UK.</p>}
      {pricing && (player.inputThrough || player.latestLeagueAppearance) && <p className="hint">
        {player.latestLeagueAppearance && <>Latest league appearance {researchDate(player.latestLeagueAppearance)}. </>}
        {player.inputThrough && <>Model history through {researchDate(player.inputThrough)}.</>}
      </p>}
      <nav className="profile-nav" aria-label="Player research sections" onClick={e => { const link=e.target instanceof Element ? e.target.closest("a") : null;
        if (link && sheet) { e.preventDefault(); document.getElementById(link.hash.slice(1))?.scrollIntoView({block:"start"}); } }}>
        <a href="#player-form">Season stats</a><a href="#compare-players">Compare players</a>{showMarkets && <a href="#player-prices">Recorded odds</a>}
      </nav>
      <div id="compare-players"><PlayerPicker caption="Compare with" label="Compare with another player" value={peer?.key ?? ""} onChange={setCompare}
        options={[{value:"",name:"Choose a player"},...all.filter(o => o.key !== formKey(side,index)).map(o => ({value:o.key,name:o.p.name,image:o.p.image,detail:o.club}))]}/></div>
      <div id="player-form"><Stats player={player} peer={peer?.p} data={data} competition={competition} scopeName={scopeName} catalog={catalog} venue={venue}/></div>
      {showMarkets && <div id="player-prices"><RecordedPlayerMarkets key={formKey(side,index)} player={player}/></div>}
      {player.href && <Link className="to-club" href={clubLink(player.href)} prefetch={false}>Open {player.name} in the club squad · {scopeName} ↗</Link>}
      <p className="hint">Player stats recorded through {researchDate(team.statsAt)}. Per-90 rates use the minutes with each stat recorded.</p></>}
    </> : <>
      <h2 id="frv-profile-heading">{all.length > 0 ? "Choose a player" : "Player research"}</h2>
      {all.length > 0 ? <><p className="hint">{requested ? `${requested} is not in this XI. ` : ""}Tap a name on the pitch or choose one here. Stats open on the {data.scope === "league" ? data.teams[0].league : data.scope}; other competitions are one tap away.</p>
        <PlayerPicker caption="Player" label="Choose a player" value="" onChange={choosePlayer} options={choices}/></>
        : <p className="hint">Player profiles appear here once the line-up is in. The club penalty orders above are already current.</p>}
    </>}</PlayerFrame></div>
  </div></main>;
}
