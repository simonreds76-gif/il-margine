"use client";

import Link from "next/link";
import Image from "next/image";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { FixtureResearch, FixturePlayer } from "@/lib/fixture-research";
import type { ResearchPlayerMatch } from "@/lib/football-research";
import { RecordedPlayerMarkets } from "./RecordedPlayerMarkets";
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
  const eligible = matches.filter(m => m.minutes > 0 && m[key] !== null);
  const minutes = eligible.reduce((a, m) => a + m.minutes, 0);
  const total = eligible.reduce((a, m) => a + (m[key] ?? 0), 0);
  return { n: eligible.length, mins: minutes, total, rate: minutes ? 90 * total / minutes : null };
}

function initialIndex(team: Team, name?: string) {
  const explicit = team.players.findIndex(p => p.name === name);
  if (name) return explicit;
  return team.players.reduce((best, p, i, all) => p.offers.length > all[best].offers.length ? i : best, 0);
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

function Lineup({ team, selected, onSelect }: { team: Team; selected: number; onSelect: (i: number) => void }) {
  const placed = Boolean(team.formation && team.players.length === 11 && team.players.every(p => Number.isInteger(p.row)) &&
    team.players.filter(p => p.row === -1).length === 1 && new Set(team.players.map(p => p.row)).size >= 3);
  const rows = placed ? [...new Set(team.players.map(p => p.row))].sort((a,b) => (b ?? 0) - (a ?? 0)) : [null];
  return <div className={placed ? "pitch" : "xi-list"} role="group" aria-label={team.name + " lineup"}>
    {rows.map(row => <ul className={placed ? "pitch__line" : "xi-grid"} key={String(row)}>{team.players.map((p, i) => !placed || row === p.row ?
      <li key={p.name}><button type="button" className="player" aria-pressed={i === selected} aria-label={p.name}
        aria-controls="frv-profile-heading" onClick={() => onSelect(i)}><span className="player__shirt"><Portrait player={p} /></span>
        <span className="player__copy"><span className="player__name">{p.name}</span>{(p.role || p.penalty) && <small>{[p.role, p.penalty ? "Penalties" : null].filter(Boolean).join(" · ")}</small>}</span>
      </button></li> : null)}</ul>)}
  </div>;
}

function Stats({ player, peer, data }: { player: FixturePlayer; peer?: FixturePlayer; data: FixtureResearch }) {
  const [venue, setVenue] = useState("all");
  const filter = (p: FixturePlayer) => p.matches.filter(m => venue === "all" || m.venue === venue);
  const matches = filter(player);
  const keys: Metric[] = player.role?.toLowerCase().match(/goalkeep|^gk$|^g$/) ? ["saves", "fouls", "tackles"] : outfield;
  const minutes = matches.reduce((sum, m) => sum + m.minutes, 0);
  return <div className="block">
    <div className="stat-heading"><h3>{peer ? "Player comparison" : "League form"}</h3>
      <select value={venue} onChange={e => setVenue(e.target.value)} aria-label="Venue for player statistics">
        <option value="all">All venues</option><option value="home">Home</option><option value="away">Away</option></select></div>
    <p className="hint">{data.season} · {matches.length} recorded {matches.length === 1 ? "appearance" : "appearances"} · {minutes.toLocaleString("en-GB")} minutes</p>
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
      })}</tbody></table> : <p className="hint">No verified appearance data in this view.</p>}
    {matches.length > 0 && <details><summary>Match log <span>{matches.length}</span></summary>
      <table className="stats"><thead><tr><th scope="col">Opponent</th><th scope="col">Min</th><th scope="col">{keys[0] === "saves" ? "Saves" : "Shots"}</th><th scope="col">xG</th></tr></thead>
        <tbody>{matches.map(m => <tr key={m.date + m.opponent}><th scope="row">{m.opponent}<small>{researchDate(m.date)} · {m.venue}</small></th>
          <td>{m.minutes}</td><td>{(keys[0] === "saves" ? m.saves : m.shots) ?? "—"}</td><td>{m.xg?.toFixed(2) ?? "—"}</td></tr>)}</tbody></table>
    </details>}
  </div>;
}

export default function FixtureResearchView({ data, initialSide, initialPlayer }: { data: FixtureResearch; initialSide: 0|1; initialPlayer?: string }) {
  const [side, setSide] = useState<number>(initialSide);
  const [index,setIndex] = useState(() => initialIndex(data.teams[initialSide], initialPlayer));
  const [compare,setCompare] = useState("");
  const [sheet,setSheet] = useState(false);
  const opener = useRef<HTMLElement|null>(null);
  const panel = useRef<HTMLHeadingElement>(null);
  const team = data.teams[side], player = team.players[index];
  const all = data.teams.flatMap((t,s) => t.players.map((p,i) => ({ key: formKey(s,i), p, club: t.name })));
  const peer = all.find(option => option.key === compare && option.key !== formKey(side,index));
  function show(s:number, i:number, scroll:boolean) {
    setSide(s); setIndex(i); setCompare("");
    const url = new URL(window.location.href);
    url.searchParams.set("side", String(s));
    if (data.teams[s].players[i]) url.searchParams.set("player", data.teams[s].players[i].name);
    else url.searchParams.delete("player");
    if (url.href !== window.location.href) window.history.pushState(null, "", url);
    if (scroll && window.matchMedia("(max-width: 760px)").matches) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setSheet(true);
    }
  }
  useEffect(() => {
    const restore = () => { const url = new URL(window.location.href); const s = url.searchParams.get("side") === "1" ? 1 : 0;
      setSide(s); setIndex(initialIndex(data.teams[s],url.searchParams.get("player") ?? undefined)); setCompare(""); setSheet(false); };
    window.addEventListener("popstate",restore); return () => window.removeEventListener("popstate",restore);
  },[data]);
  const lineupText = data.status === "confirmed" ? "Confirmed XI" : data.status === "expected" ? "Expected XI" : "Lineup pending";
  return <main className="frv"><div className="frv__main">
    <nav className="crumb" aria-label="Breadcrumb"><Link href="/fair-odds-lab" prefetch={false}>Fair Odds Lab</Link><span>/</span>Fixture research</nav>
    <div className="matchday"><header className="card matchday__fixture">
      <p className="eyebrow">{data.competition} <span>·</span> {researchDate(data.kickoff,true)} UK</p>
      <h1 className="fixture-title">{data.teams.map((t,s) => <span key={t.name}>{s === 1 && <i>v </i>}{t.name}</span>)}</h1>
      <div className="club-links">{data.teams.map(t => <div className="club-form-link" key={t.name}>
        {t.crest && <Image unoptimized src={t.crest} alt="" width={36} height={36}/>}
        <div>{t.clubHref ? <Link prefetch={false} href={t.clubHref} aria-label={t.name+" club profile"}>{t.name} <span aria-hidden="true">↗</span></Link> : <strong>{t.name}</strong>}
          {t.form.length > 0 && <ol aria-label={t.name + " last " + t.form.length + " league results, oldest first"}>{t.form.map(m => <li key={m.date}
            title={researchDate(m.date)+" · "+m.opponent+" · "+m.score} aria-label={m.result+" against "+m.opponent+", "+m.score} data-result={m.result}>{m.result}</li>)}</ol>}
        </div></div>)}</div>
      {data.archived && <p className="hint">Archived pre-match edition · {data.boardAt && researchDate(data.boardAt,true)} UK</p>}
    </header>
    <section className="card matchday__lineup" aria-labelledby="frv-lineup-heading">
      <header className="stat-heading"><h2 id="frv-lineup-heading">Line-ups</h2><span className="status" data-confirmed={data.status === "confirmed"}>{data.status === "confirmed" && "✓ "}{lineupText}</span></header>
      <div className="segmented" role="group" aria-label="Choose team">{data.teams.map((t,s) =>
        <button type="button" key={t.name} aria-pressed={side === s} onClick={() => show(s,initialIndex(t),false)}>{t.name}</button>)}</div>
      <div className="xi-meta"><span>{team.players.length}/11 starters listed{team.formation ? " · "+team.formation : ""}</span>
        {data.lineupAt && <time dateTime={data.lineupAt}>Checked {researchDate(data.lineupAt,true)} UK</time>}</div>
      {team.players.length > 0 ? <Lineup team={team} selected={index} onSelect={i => show(side,i,true)} /> : <p className="hint">Waiting for this starting XI.</p>}
    </section>
    <PlayerFrame sheet={sheet} close={() => {setSheet(false); requestAnimationFrame(() => opener.current?.focus({preventScroll:true}));}}>{player ? <>
      <div className="profile__head"><span className="profile__shirt"><Portrait player={player}/></span><div>
        <p className="eyebrow">{team.name}{player.role ? " · "+player.role : ""}</p><h2 id="frv-profile-heading" ref={panel} tabIndex={-1}>{player.name}</h2></div></div>
      <dl className="figures">{player.expectedMinutes != null && <div><dt>Expected minutes</dt><dd>{Math.round(player.expectedMinutes)}</dd></div>}
        {player.fair != null && <div><dt>Anytime fair odds{player.limited ? "*" : ""}</dt><dd>{player.fair.toFixed(2)}</dd></div>}
        {player.penalty && <div><dt>Penalty duty</dt><dd>First choice</dd></div>}</dl>
      {player.fair != null && <p className="hint">Scorer estimate if starting{player.fairAt ? " · "+researchDate(player.fairAt,true)+" UK" : ""}{player.limited ? " · Limited player history" : ""}.</p>}
      <nav className="profile-nav" aria-label="Player research sections" onClick={e => { const link=e.target instanceof Element ? e.target.closest("a") : null;
        if (link && sheet) { e.preventDefault(); document.getElementById(link.hash.slice(1))?.scrollIntoView({block:"start"}); } }}>
        <a href="#player-prices">Odds{player.offers.length ? " & lines" : ""}</a><a href="#player-form">League stats</a><a href="#compare-players">Compare players</a>
      </nav>
      <div id="player-prices"><RecordedPlayerMarkets key={formKey(side,index)} player={player}/></div>
      <label className="compare" id="compare-players">Compare with <select aria-label="Compare with another player" value={peer?.key ?? ""} onChange={e => setCompare(e.target.value)}><option value="">Choose a player</option>
        {all.filter(o => o.key !== formKey(side,index)).map(o => <option key={o.key} value={o.key}>{o.p.name} · {o.club}</option>)}</select></label>
      <div id="player-form"><Stats player={player} peer={peer?.p} data={data}/></div>
      {player.href && <Link className="to-club" href={player.href} prefetch={false}>Open {player.name} in the club squad ↗</Link>}
      <p className="hint">Player stats recorded through {researchDate(data.statsAt)}. Per-90 rates use the minutes with each stat recorded.</p>
    </> : <h2 id="frv-profile-heading">{team.players.length ? "That player is no longer listed in this XI. Choose a starter." : "Player profiles will appear with the lineup"}</h2>}</PlayerFrame></div>
  </div></main>;
}
