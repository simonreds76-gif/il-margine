'use client';

import Image from 'next/image';
import { useEffect, useState } from 'react';
import { Crest, dateText, dayKey, Face, Icon, leagueLogo, leagues, timeText } from '@/components/football-atlas/fixtures/board-text';
import { airStale, likeliest, percent, upcomingAir } from '@/lib/air-control';
import AirMatchRow from './AirMatchRow';
import { useAirBoard } from './useAirBoard';

const covered = Object.entries(leagues).filter(([key]) => key !== 'championship');
const dayName = (day: string) => new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: 'UTC' }).format(new Date(`${day}T12:00:00Z`));

export default function AirBoard({ crests }: { crests: Record<string, string> }) {
  const { board, ready, now } = useAirBoard();
  const [league, setLeague] = useState('all'), [focus, setFocus] = useState<number | null>(null);
  useEffect(() => { const asked = Number(new URLSearchParams(window.location.search).get('match')); if (!asked) return; const timer = setTimeout(() => setFocus(asked), 0); return () => clearTimeout(timer); }, []);
  useEffect(() => { if (!focus || !board) return; const frame = requestAnimationFrame(() => document.getElementById(`air-${focus}`)?.scrollIntoView({ block: 'start', behavior: 'smooth' })); return () => cancelAnimationFrame(frame); }, [focus, board]);
  if (!board) return <div className="fm-empty ac-loading" role="status"><Icon name="calendar" /><h2>{ready ? 'The matches could not be loaded' : 'Loading the next matches'}</h2><p>{ready ? 'Please try again in a few minutes.' : 'Line-ups, heights and headed shots.'}</p></div>;
  const upcoming = upcomingAir(board, now), shown = upcoming.filter(m => league === 'all' || m.league === league), best = likeliest(shown, 8);
  const days = [...new Set(shown.map(m => dayKey(m.kickoff)))];
  return <section className="fm-board" id="air-board">
    <div className="fm-leagues" role="group" aria-label="Filter matches by league">{[['all', 'All leagues'], ...covered].map(([key, name]) => {
      const count = upcoming.filter(m => key === 'all' || m.league === key).length;
      return <button type="button" className="fm-league" key={key} title={name} aria-pressed={league === key} data-empty={!count} onClick={() => setLeague(key)}>
        <span className={`fm-league-logo${key === 'all' ? ' fm-league-all' : ''}`}>{key === 'all' ? <span aria-hidden="true">All</span> : <Image src={leagueLogo(key)} width={28} height={28} alt="" unoptimized />}</span>
        <span className="fm-league-name">{name}</span><span className="fm-league-count">{count}<span className="sr-only"> matches</span></span></button>;
    })}</div>
    {airStale(board, now) && <p className="fm-warning" role="status"><Icon name="clock" />Last updated {dateText(board.checkedAt)} at {timeText(board.checkedAt)}. Line-ups may have changed since.</p>}

    {best.length > 0 && <section className="ac-best" aria-labelledby="ac-best-title"><h2 id="ac-best-title">Most likely to head a shot</h2>
      <ol>{best.map(({ match, side, player }) => <li key={`${match.id}-${player.n}`}><button type="button" onClick={() => setFocus(match.id)}>
        <Face src={player.img} /><span className="ac-who"><strong>{player.n}</strong><small><Crest src={crests[match.sides[side].club] ?? null} />{side === 0 ? 'v' : 'at'} {match.sides[1 - side].club}</small></span><b>{percent(player.c!)}</b></button></li>)}</ol></section>}

    {!shown.length ? <div className="fm-empty"><Icon name="calendar" /><h2>No matches in the next eight days</h2><p>{upcoming.length ? `${leagues[league]} is on a break. Try another league.` : 'The five leagues are on a break. Matches appear here eight days before kick-off.'}</p></div>
      : days.map(day => { const list = shown.filter(m => dayKey(m.kickoff) === day); return <section className="fm-day" key={day}><h2><span>{dayName(day)}</span>{dateText(day)}<small>{list.length} {list.length === 1 ? 'match' : 'matches'}</small></h2>
        <div className="fm-group"><div className="fm-colhead ac-colhead" aria-hidden="true"><span>Kick-off</span><span>Match</span><span>Headed shots expected</span><span>Most likely, each side</span><span>Line-ups</span><span /></div>
          {list.map(m => <AirMatchRow key={`${m.id}-${focus === m.id}`} match={m} crests={crests} average={board.average} focused={focus === m.id} />)}</div></section>; })}
    <p className="fm-fine">UK time. Updated {dateText(board.checkedAt)} at {timeText(board.checkedAt)}. Match statistics through {dateText(board.through)}.</p>
  </section>;
}
