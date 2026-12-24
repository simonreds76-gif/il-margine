'use client';

import { useState } from 'react';
import { Face } from '@/components/football-atlas/fixtures/board-text';
import { heightLanes, heights, pitchPoint, type AirMatch, type AirShot, type AirSide } from '@/lib/air-control';

const outcome = { g: 'goal', s: 'saved', b: 'blocked', p: 'hit the post', m: 'off target' };
type Kind = 'all' | 'set' | 'open';

/** Headed shots on a real-size penalty area, goal at the top. Filled = the attacking club's own; ring = what the defenders allowed. */
function Pitch({ own, faced, label }: { own: AirShot[]; faced: AirShot[]; label: string }) {
  const dots = [...faced.map(s => ({ s, own: false })), ...own.map(s => ({ s, own: true }))].sort((a, b) => b.s[2] - a.s[2]);
  return <svg className="ac-pitch" viewBox="-21 -2.6 42 23" role="img" aria-label={label}>
    <g className="ac-lines"><path d="M-21 0H21M-20.16 0V16.5H20.16V0M-9.16 0V5.5H9.16V0M-7.3 16.5A9.15 9.15 0 0 0 7.3 16.5" /><circle cx="0" cy="11" r=".22" /></g>
    <path className="ac-goal" d="M-3.66 0V-2H3.66V0" />
    {dots.map(({ s, own }, i) => {
      const { x, y } = pitchPoint(s), r = .55 + Math.sqrt(s[2]) * 1.5;
      return <g key={i} data-own={own} data-goal={s[3] === 'g'} className="ac-dot"><title>{`${s[5]}: ${outcome[s[3]]}, ${s[2].toFixed(2)} xG${s[4] ? ', set piece' : ''}`}</title>
        <circle cx={Math.max(-20.4, Math.min(20.4, x))} cy={Math.min(19.6, y)} r={r} />{s[3] === 'g' && <circle className="ac-dot-goal" cx={Math.max(-20.4, Math.min(20.4, x))} cy={Math.min(19.6, y)} r={r + .45} />}</g>;
    })}
  </svg>;
}
export function MapTab({ match }: { match: AirMatch }) {
  const [kind, setKind] = useState<Kind>('all');
  const pick = (shots: AirShot[]) => shots.filter(s => kind === 'all' || (kind === 'set') === !!s[4]);
  return <>
    <div className="ac-kinds" role="group" aria-label="Which headed shots">{([['all', 'All headed shots'], ['set', 'Corners and set pieces'], ['open', 'Open play']] as const).map(([key, label]) => <button type="button" className="fm-opt" key={key} aria-pressed={kind === key} onClick={() => setKind(key)}>{label}</button>)}</div>
    <div className="ac-maps">{([0, 1] as const).map(i => {
      const attack = match.sides[i], defence = match.sides[1 - i], own = pick(attack.shots), faced = pick(defence.faced);
      const goals = (list: AirShot[]) => list.filter(s => s[3] === 'g').length;
      return <section key={i} data-side={i === 0 ? 0 : 2}>
        <h3>{attack.club} attacking</h3>
        {attack.mapped + defence.mapped === 0 ? <p className="fm-note">No mapped matches yet for these clubs.</p> : <>
          <Pitch own={own} faced={faced} label={`${attack.club}: ${own.length} headed shots in the last ${attack.mapped} league matches. ${defence.club} allowed ${faced.length} in their last ${defence.mapped}.`} />
          <p className="ac-key"><span><i data-own="true" /><b>{own.length}</b> by {attack.club}, {goals(own)} in</span><span><i data-own="false" /><b>{faced.length}</b> allowed by {defence.club}, {goals(faced)} in</span></p>
        </>}
      </section>;
    })}</div>
    <p className="fm-fine">Last {Math.max(...match.sides.map(s => s.mapped))} league matches of each club. A bigger dot is a better chance. An outer ring means a goal.</p>
  </>;
}

const LOW = 164, HIGH = 204;
function Ladder({ side, below }: { side: AirSide; below: boolean }) {
  const placed = heightLanes(side.players, 4.2), rows = Math.max(1, ...placed.map(p => p.lane + 1));
  return <ul className="ac-ladder" data-below={below} style={{ height: `calc(${rows} * var(--step) + 8px)` }}>{placed.map(({ player, lane }) =>
    <li key={player.n} style={{ left: `${(Math.max(LOW, Math.min(HIGH, player.cm!)) - LOW) / (HIGH - LOW) * 100}%`, [below ? 'top' : 'bottom']: `calc(${lane} * var(--step) + 6px)` }} data-keeper={player.pos === 'GK'} title={`${player.n}, ${player.cm} cm`}>
      <Face src={player.img} /><b aria-hidden="true">{player.cm}</b><span className="sr-only">{player.n}, {player.cm} centimetres{player.pos === 'GK' ? ', goalkeeper' : ''}</span></li>)}</ul>;
}
export function HeightTab({ match }: { match: AirMatch }) {
  const [a, b] = match.sides, [x, y] = match.sides.map(heights);
  const missing = match.sides.flatMap(s => s.players.filter(p => p.cm === null).map(p => p.n));
  const rows = [['Average height', x.mean, y.mean, 170, 1, ' cm'], ['Three tallest, average', x.top, y.top, 170, 1, ' cm'], ['Players 185 cm or taller', x.tall, y.tall, 0, 0, '']] as const;
  return <>
    <div className="ac-heights">
      <h3 data-side="0">{a.club}</h3>
      <Ladder side={a} below={false} />
      <div className="ac-axis" aria-hidden="true">{[170, 180, 190, 200].map(cm => <span key={cm} style={{ left: `${(cm - LOW) / (HIGH - LOW) * 100}%` }}>{cm}</span>)}<em>cm</em></div>
      <div data-side="2"><Ladder side={b} below /></div>
      <h3 data-side="2">{b.club}</h3>
    </div>
    <Duel match={match} rows={rows.map(([label, l, r, floor, digits, unit]) => ({ label, left: l, right: r, floor, digits, unit }))} />
    <p className="fm-fine">Outfield starters only in the averages.{missing.length > 0 && ` No height on file for ${missing.join(', ')}.`}</p>
  </>;
}

type Row = { label: string; left: number | null; right: number | null; floor?: number; digits?: number; unit?: string; average?: number };
function Duel({ match, rows }: { match: AirMatch; rows: Row[] }) {
  return <ul className="fm-duel">{rows.map(({ label, left, right, floor = 0, digits = 1, unit = '', average }) => {
    const top = Math.max(left ?? 0, right ?? 0, average ?? 0) - floor || 1, width = (v: number | null) => `${v === null ? 0 : Math.max(2, (v - floor) / top * 100)}%`;
    const text = (v: number | null) => v === null ? 'Not known' : `${v.toFixed(digits)}${unit}`;
    return <li key={label}><b>{text(left)}</b><span>{label}{average !== undefined && <small> average club {average.toFixed(digits)}{unit}</small>}</span><b>{text(right)}</b>
      <i data-side="0" aria-hidden="true"><i style={{ width: width(left) }} /></i><i data-side="2" aria-hidden="true"><i style={{ width: width(right) }} /></i></li>;
  })}<li className="sr-only">Left: {match.sides[0].club}. Right: {match.sides[1].club}.</li></ul>;
}
export function SupplyTab({ match, average }: { match: AirMatch; average: number[] }) {
  const [a, b] = match.sides, share = (v: number | null) => v === null ? null : v * 100;
  return <>
    <Duel match={match} rows={[
      { label: 'Headed shots a match', left: a.head, right: b.head, average: average[3] },
      { label: 'Headed shots allowed', left: a.allowed, right: b.allowed, average: average[3] },
      { label: 'From corners and set pieces', left: a.setpiece, right: b.setpiece, average: average[4] },
      { label: 'Aerial duels won', left: share(a.duels), right: share(b.duels), digits: 0, unit: '%', average: 50 },
      { label: 'Crosses that find a teammate', left: a.found, right: b.found, average: average[2] },
      { label: 'Crosses', left: a.crosses, right: b.crosses, average: average[1] },
      { label: 'Corners', left: a.corners, right: b.corners, average: average[0] },
    ]} />
    <p className="fm-fine">Per match, over each club&rsquo;s last {Math.min(a.games, b.games)} league matches.</p>
  </>;
}
