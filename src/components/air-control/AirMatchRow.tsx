'use client';

import Image from 'next/image';
import { useState, type CSSProperties } from 'react';
import { Crest, dateText, Face, Icon, leagueLogo, leagues, longDate, timeText } from '@/components/football-atlas/fixtures/board-text';
import { byChance, fairOdds, percent, type AirMatch, type AirPlayer, type AirSide } from '@/lib/air-control';
import { matchColours } from '@/lib/club-colours';
import { HeightTab, MapTab, SupplyTab } from './AirCharts';

const tabs = [['threat', 'Players', 'players'], ['map', 'Header map', 'meetings'], ['height', 'Height', 'season'], ['supply', 'Duels and crosses', 'odds']] as const;
type Tab = typeof tabs[number][0];
const role: Record<AirPlayer['pos'], string> = { GK: 'Goalkeeper', CB: 'Centre-back', FB: 'Full-back', M: 'Midfielder', W: 'Winger', ST: 'Striker' };
export const statusText = { confirmed: 'Confirmed line-ups', expected: 'Expected line-ups', last: 'Last line-ups used' };

/** Expected headed shots of both clubs on one bar. */
function Expected({ match }: { match: AirMatch }) {
  const [a, b] = match.sides;
  return <span className="ac-expected"><span className="sr-only">Expected headed shots: {a.club} {a.xh.toFixed(1)}, {b.club} {b.xh.toFixed(1)}. </span>
    <b aria-hidden="true">{a.xh.toFixed(1)}</b><span aria-hidden="true"><i data-side="0" style={{ flexGrow: a.xh }} /><i data-side="2" style={{ flexGrow: b.xh }} /></span><b aria-hidden="true">{b.xh.toFixed(1)}</b></span>;
}
function Side({ side, crest, open, away }: { side: AirSide; crest: string | null; open: boolean; away?: boolean }) {
  return <span className="fm-side">
    {open && crest ? <Image className="fm-bigcrest" src={crest} alt="" width={84} height={84} unoptimized /> : <Crest src={crest} />}
    <strong><span className="sr-only">{away ? 'Away' : 'Home'}: </span>{side.club}</strong>
    {open && side.shape && <span className="ac-shape">{side.shape}</span>}
  </span>;
}

/** One starter: his chance, and his last matches when opened. */
function Player({ player: p, top, crests }: { player: AirPlayer; top: number; crests: Record<string, string> }) {
  const most = Math.max(2, ...(p.last ?? []).map(l => l[3]));
  return <li><details className="ac-player">
    <summary><Face src={p.img} /><span className="ac-who"><strong>{p.n}</strong><small>{role[p.pos]}{p.cm !== null && ` · ${p.cm} cm`}</small></span>
      <span className="ac-chance">{p.c ? <><b>{percent(p.c)}</b><i aria-hidden="true"><i style={{ width: `${p.c / top * 100}%` }} /></i></> : <small>Too few matches</small>}</span><span className="fm-chev"><Icon name="chevron" /></span></summary>
    <div className="ac-detail">
      <dl>
        {p.c ? <div><dt>Fair odds, a headed shot</dt><dd>{fairOdds(p.c)}</dd></div> : null}
        {p.on ? <div><dt>Fair odds, one on target</dt><dd>{fairOdds(p.on)} <small>{percent(p.on)}</small></dd></div> : null}
        {p.r !== null && p.r !== undefined && <div><dt>Headed shots per 90</dt><dd>{p.r.toFixed(2)}</dd></div>}
        {!!p.met && <div><dt>Aerial duels won</dt><dd>{Math.round(p.won! / p.met * 100)}% <small>{p.won} of {p.met}</small></dd></div>}
      </dl>
      {!!p.last?.length && <ol className="ac-last" aria-label="Headed shots in his last league matches, latest on the right">{[...p.last].reverse().map(([day, against, minutes, shots, won, met]) =>
        <li key={day}><span className="ac-bar" aria-hidden="true"><i data-none={shots === 0} style={{ height: `${shots / most * 100}%` }} /></span><b>{shots}<span className="sr-only"> headed shots</span></b><span className="ac-against" title={against}><Crest src={crests[against] ?? null} /><span className="sr-only">against {against}</span></span><small>{minutes}&prime;</small>{met !== null && <small>{won}/{met}<span className="sr-only"> aerial duels won</span></small>}</li>)}</ol>}
    </div>
  </details></li>;
}
function PlayersTab({ match, crests }: { match: AirMatch; crests: Record<string, string> }) {
  const top = Math.max(.1, ...match.sides.flatMap(s => s.players.map(p => p.c ?? 0)));
  return <>
    <div className="ac-teams">{match.sides.map((side, i) => <section key={side.club} data-side={i === 0 ? 0 : 2}>
      <h3>{side.club}<small>{side.xh.toFixed(1)} headed shots expected</small></h3>
      <ul>{byChance(side).map(p => <Player key={p.n} player={p} top={top} crests={crests} />)}</ul></section>)}</div>
    <p className="fm-fine">The chance is for at least one headed shot, on or off target, if he starts. Tap a player for his fair odds and last matches: headed shots, minutes, aerial duels won.</p>
  </>;
}

export default function AirMatchRow({ match: m, crests, average, focused, start }: { match: AirMatch; crests: Record<string, string>; average: number[]; focused: boolean; start?: Tab }) {
  const [open, setOpen] = useState(focused), [tab, setTab] = useState<Tab>(start ?? 'threat');
  const [home, away] = m.sides, [a, b] = matchColours(home.club, away.club);
  const threats = m.sides.map(side => byChance(side)[0]);
  return <article className="fm-row ac-row" id={`air-${m.id}`} style={{ scrollMarginTop: 100, '--a': a, '--b': b } as CSSProperties} aria-label={`${home.club} versus ${away.club}`}>
    <details open={open} onToggle={e => { if (e.target === e.currentTarget) setOpen(e.currentTarget.open); }}>
      <summary><span className="fm-rowgrid">
        <span className="fm-when">
          {open && <span className="fm-date">{longDate(m.kickoff)}</span>}
          <time dateTime={m.kickoff}>{timeText(m.kickoff)}</time>
          <span className="fm-comp" title={leagues[m.league]}><Image src={leagueLogo(m.league)} alt="" width={16} height={16} unoptimized /><span className="sr-only">{leagues[m.league]}</span></span>
        </span>
        <span className="fm-sides"><Side side={home} crest={crests[home.club] ?? null} open={open} /><Side side={away} crest={crests[away.club] ?? null} open={open} away /></span>
        <span className="fm-chance"><Expected match={m} />{open && <small className="ac-caption">headed shots expected</small>}</span>
        <span className="ac-threats">{threats.map((p, i) => p?.c ? <span key={i} data-side={i === 0 ? 0 : 2}><Face src={p.img} /><span>{p.n}</span><b>{percent(p.c)}</b></span> : null)}</span>
        <span className="ac-status" data-status={m.status}>{statusText[m.status]}</span>
        <span className="fm-chev"><Icon name="chevron" /></span>
        <span className="sr-only">Open or close players, header map, height, duels and crosses.</span>
      </span></summary>
      {open && <div className="fm-panel">
        <div className="fm-tabs" role="group" aria-label={`${home.club} v ${away.club}`}>{tabs.map(([key, label, icon]) => <button type="button" key={key} aria-pressed={tab === key} onClick={() => setTab(key)}><Icon name={icon} />{label}</button>)}</div>
        <div className="fm-tab">
          <p className="ac-lineup" data-status={m.status}><b>{statusText[m.status]}.</b> {m.status === 'last' ? 'We use each club’s last starting eleven until expected line-ups arrive, about two days before kick-off.' : m.seen && `${m.status === 'expected' ? 'They can still change. ' : ''}First seen ${dateText(m.seen)} at ${timeText(m.seen)}.`}</p>
          {tab === 'threat' && <PlayersTab match={m} crests={crests} />}
          {tab === 'map' && <MapTab match={m} />}
          {tab === 'height' && <HeightTab match={m} />}
          {tab === 'supply' && <SupplyTab match={m} average={average} />}
        </div>
      </div>}
    </details>
  </article>;
}
