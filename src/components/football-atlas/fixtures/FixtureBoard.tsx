'use client';

import Image from 'next/image';
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { useMatchOdds } from '@/components/match-odds/useMatchOdds';
import { biggestMove, currentOdds, MOVE_MINIMUM } from '@/lib/match-odds';
import { dateText, dayKey, Icon, leagueLogo, leagues, offsetDay, timeText } from './board-text';
import type { MatchdayExtras } from './extras';
import { matchesHistoryFilter, type HistoryFilter, type OutcomeFilter } from './history-filter';
import MatchRow from './MatchRow';
import type { EvidencePayload, FixtureBoard as Board, FixtureCard } from './types';

/* Football Matchday: the filters and the list of matches. Each row shows the best UK odds, the win
   chance behind them and the last meetings; MatchRow opens it. Recorded prices are historical;
   current odds come only from the match odds file and are never mixed with them. */

export default function FixtureBoard({ board, renderedAt, extras, historyControls, covered = false, additions = {}, onExpand = () => {} }: { board: Board; renderedAt: number; extras: MatchdayExtras; historyControls?: ReactNode; covered?: boolean; additions?: Record<string, number>; onExpand?: () => void }) {
  const activeLeagues = Object.entries(leagues).filter(([key]) => key !== 'championship');
  const allLeaguesLabel = 'All leagues';
  const [league, setLeague] = useState('all'), [period, setPeriod] = useState('next'), [query, setQuery] = useState('');
  const [history, setHistory] = useState<HistoryFilter>('all'), [limit, setLimit] = useState(16);
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>('all');
  const [sort, setSort] = useState<'time' | 'move'>('time');
  const [now, setNow] = useState(renderedAt);
  const { board: oddsBoard, ready: oddsReady } = useMatchOdds();
  const [from, setFrom] = useState(''), [to, setTo] = useState('');
  const [focus, setFocus] = useState<{ id: string; kind?: 'clubs' | 'managers' } | null>(null);
  // Presentation state only: phone disclosures for search and secondary filters.
  const [searchOpen, setSearchOpen] = useState(false), [filtersOpen, setFiltersOpen] = useState(false);
  const searchId = useId();
  useEffect(() => { const params = new URLSearchParams(window.location.search); const id = params.get('fixture'); if (!id || !board.fixtures.some(f => f.id === id)) return; const asked = params.get('history'), kind = asked === 'clubs' || asked === 'managers' ? asked : undefined, timer = setTimeout(() => setFocus({ id, kind }), 0); return () => clearTimeout(timer); }, [board.fixtures]);
  useEffect(() => { if (!focus) return; const frame = requestAnimationFrame(() => document.getElementById(focus.id)?.scrollIntoView({ block: 'start' })); return () => cancelAnimationFrame(frame); }, [focus]);
  const request = useRef<{ version: string; promise: Promise<EvidencePayload> } | null>(null);
  useEffect(() => { const initial = setTimeout(() => setNow(Date.now()), 0); const tick = setInterval(() => setNow(Date.now()), 60000); return () => { clearTimeout(initial); clearInterval(tick); }; }, []);
  const { version: boardVersion, evidenceUrl } = board;
  const load = useCallback(() => {
    if (!request.current || request.current.version !== boardVersion) {
      const version = boardVersion;
      const promise = fetch(evidenceUrl).then(async response => {
        if (!response.ok) throw new Error();
        const data = await response.json() as EvidencePayload;
        if (data.version !== version) throw new Error();
        return data;
      }).catch(error => { if (request.current?.version === version) request.current = null; throw error; });
      request.current = { version, promise };
    }
    return request.current.promise;
  }, [boardVersion, evidenceUrl]);
  const stale = now >= Date.parse(board.expiresAt), upcoming = board.fixtures.filter(f => Date.parse(f.kickoff) > now).sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff) || a.id.localeCompare(b.id));
  const oddsFor = (f: FixtureCard) => currentOdds(oddsBoard, { league: f.league, home: f.home.providerId, away: f.away.providerId, kickoff: f.kickoff }, now);
  // "Next fixtures" starts at the chosen league's own next match, so a league on its winter break is never an empty list.
  const nextIn = (key: string) => upcoming.find(f => key === 'all' || f.league === key);
  const first = dayKey(nextIn(league)?.kickoff ?? upcoming[0]?.kickoff ?? now);
  const today = dayKey(now), weekday = new Date(`${today}T12:00:00Z`).getUTCDay();
  const monday = offsetDay(today, -(weekday === 0 ? 6 : weekday - 1));
  const start = period === 'week' ? today : period === 'following' ? offsetDay(monday, 7) : period === 'custom' ? from || today : first;
  const end = period === 'week' ? offsetDay(monday, 6) : period === 'following' ? offsetDay(monday, 13) : period === 'custom' ? to || board.windowEnd : period === 'all' ? board.windowEnd : offsetDay(first, 6);
  const term = query.trim().toLocaleLowerCase();
  const dated = upcoming.filter(f => dayKey(f.kickoff) >= start && dayKey(f.kickoff) <= end);
  const leagueCounts = Object.fromEntries(activeLeagues.map(([key]) => [key, dated.filter(f => f.league === key).length]));
  const candidates = focus ? board.fixtures.filter(f => f.id === focus.id) : dated.filter(f => (league === 'all' || f.league === league) && (!term || [f.home.name, f.away.name, f.home.manager?.name, f.away.manager?.name].join(' ').toLocaleLowerCase().includes(term)));
  const filtered = candidates.filter(f => matchesHistoryFilter(f, history, outcomeFilter, stale));
  const byMove = sort === 'move' && !focus;
  const visible = byMove ? filtered.map(f => [f, biggestMove(oddsFor(f))] as const).filter(([, move]) => move >= MOVE_MINIMUM).sort((a, b) => b[1] - a[1]).map(([f]) => f) : filtered;
  const groups = new Map<string, FixtureCard[]>();
  for (const f of visible.slice(0, limit)) { const key = byMove ? 'move' : dayKey(f.kickoff); groups.set(key, [...(groups.get(key) ?? []), f]); }
  const reset = () => { setFocus(null); setLeague('all'); setQuery(''); setHistory('all'); setOutcomeFilter('all'); setPeriod('next'); setSort('time'); setLimit(16); };
  const showSearch = searchOpen || !!query;
  const narrowed = league !== 'all' || !!query || history !== 'all' || outcomeFilter !== 'all' || period !== 'next' || sort !== 'time';
  const held = board.footballHeld ?? 0;

  return <section className="fm-board" id="fixture-board" data-version={board.version}>
    <div className="fm-controls" onChangeCapture={() => setFocus(null)} onClickCapture={e => { if ((e.target as HTMLElement).closest('button')) setFocus(null); }}>
      {focus && <p className="fm-focus-note">Showing your selected matchup. <button type="button" onClick={reset}>Show all fixtures →</button></p>}

      {/* All five leagues are always on screen: names beside the logos on wide screens, logos alone on phones. */}
      <div className="fm-leagues" role="group" aria-label="Filter upcoming fixtures by league">
        {[['all', allLeaguesLabel], ...activeLeagues].map(([key, name]) => {
          const count = key === 'all' ? dated.length : leagueCounts[key], next = nextIn(key);
          return <button type="button" className="fm-league" key={key} title={name} aria-pressed={league === key} data-empty={count === 0 && !next} onClick={() => { setLeague(key); if (!count) setPeriod('next'); setLimit(16); }}>
            <span className={`fm-league-logo${key === 'all' ? ' fm-league-all' : ''}`}>{key === 'all' ? <span aria-hidden="true">All</span> : <Image src={leagueLogo(key)} width={28} height={28} alt="" unoptimized />}</span>
            <span className="fm-league-name">{name}</span>
            <span className="fm-league-count">{count === 0 && next ? <><span className="sr-only">Next match </span>{dateText(next.kickoff)}</> : <>{count}<span className="sr-only"> {count === 1 ? 'match' : 'matches'} in selected dates</span></>}</span>
          </button>;
        })}
      </div>

      <div className="fm-bar">
        <div className="fm-days" role="group" aria-label="Fixture dates">{[['next', 'Next fixtures'], ['week', 'This week'], ['following', 'Next week'], ['all', 'All scheduled'], ['custom', 'Choose dates']].map(([value, label]) => <button type="button" key={value} aria-pressed={period === value} onClick={() => { setPeriod(value); setLimit(16); }}>{label}</button>)}</div>
        <button type="button" className="fm-search-toggle" aria-expanded={showSearch} aria-controls={searchId} onClick={() => setSearchOpen(!showSearch)}><Icon name="search" /><span className="sr-only">Find a club or manager</span></button>
        <label id={searchId} className="fm-search" data-open={showSearch}><Icon name="search" /><span className="sr-only">Find a club or manager</span><input type="search" placeholder="Club or manager" value={query} onChange={e => { setQuery(e.target.value); setLimit(16); }} /></label>
      </div>
      {period === 'custom' && <div className="fm-custom"><label>From<input type="date" value={from} onChange={e => { setFrom(e.target.value); setLimit(16); }} /></label><label>To<input type="date" value={to} min={from} onChange={e => { setTo(e.target.value); setLimit(16); }} /></label></div>}

      <div className="fm-options" data-open={filtersOpen}>
        <button type="button" className="fm-filter-toggle" aria-expanded={filtersOpen} onClick={() => setFiltersOpen(!filtersOpen)}><Icon name="filter" />Past returns and coverage{history !== 'all' ? ' · 1' : ''}</button>
        <div className="fm-sort" role="group" aria-label="Order">{([['time', 'Kick-off'], ['move', 'Biggest odds moves']] as const).map(([value, label]) => <button type="button" className="fm-opt" key={value} aria-pressed={sort === value} onClick={() => { setSort(value); setLimit(16); }}>{label}</button>)}</div>
        <div className="fm-optionset">
          <div className="fm-past" role="group" aria-label="Past ROI"><span>Past ROI</span>{([['all', 'All fixtures'], ['any', 'Positive in either'], ['both', 'Positive in both']] as const).map(([value, label]) => <button type="button" className="fm-opt" key={value} aria-pressed={history === value} disabled={stale && value !== 'all'} onClick={() => { setHistory(value); setLimit(16); }}>{label}</button>)}</div>
          {history !== 'all' && <label className="fm-select">Upcoming match outcome<select value={outcomeFilter} disabled={stale} onChange={e => { setOutcomeFilter(e.target.value as OutcomeFilter); setLimit(16); }}><option value="all">Any outcome</option><option value="home">Home team to win</option><option value="draw">Draw</option><option value="away">Away team to win</option></select></label>}
          {narrowed && <button type="button" className="fm-clear" onClick={reset}>Clear filters</button>}
          {historyControls}
        </div>
        <p className="fm-count" aria-live="polite">{league !== 'all' && !focus && <>{leagues[league]} · </>}<strong>{visible.length}</strong> fixture{visible.length === 1 ? '' : 's'}{history !== 'all' && visible.length < candidates.length && <>, {candidates.length - visible.length} left out by the filter</>} <span>{focus ? '· selected matchup' : `· ${dateText(start)} to ${dateText(end)}`}</span></p>
      </div>
      {history !== 'all' && <p className="fm-filter-note"><strong>{history === 'both' ? 'Positive past ROI in both records, on the same outcome.' : 'Positive past ROI in at least one record.'}</strong> {history === 'both' ? 'At least 3 meetings with odds in each. Shared matches can appear in both.' : 'At least 3 meetings with odds in the qualifying record.'} Club or manager history. Small samples can swing sharply; this is not a forecast.</p>}
    </div>

    <p className="fm-status">UK time · home side first{oddsBoard && <> · odds checked <b>{timeText(oddsBoard.checkedAt)}</b></>} · fixtures checked <b>{dateText(board.checkedAt)}</b></p>
    {stale && <p className="fm-warning" role="status"><Icon name="clock" />This schedule may be out of date. Kick-off times and managers may have changed, so past-return highlights are paused.</p>}

    {!visible.length ? <div className="fm-empty"><Icon name="calendar" /><h2>{byMove ? 'No odds have moved much in this view' : upcoming.length ? 'No fixtures in this view' : 'The next fixtures are being prepared'}</h2><p>{byMove ? 'Moves are measured from each match’s opening odds. Try more dates, or sort by kick-off.' : upcoming.length ? history === 'both' ? `No fixture has both histories positive ${outcomeFilter === 'all' ? 'on the same outcome' : `on ${outcomeFilter === 'draw' ? 'the draw' : `${outcomeFilter} win`}`} in this view. Try another outcome or date window, or show all fixtures.` : `The next covered fixture is on ${dateText(first)}. Try another date window or clear your filters.` : 'The published schedule has no remaining fixtures. Previous meetings remain available in Return Atlas.'}</p><button type="button" onClick={reset}>Show next fixtures <Icon name="arrow" /></button></div>
      : [...groups].map(([date, fixtures]) => <section className="fm-day" key={date}>
        {byMove ? <h2><span>Biggest odds moves since opening</span><small>{fixtures.length} shown</small></h2> : <h2><span>{new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: 'UTC' }).format(new Date(`${date}T12:00:00Z`))}</span>{dateText(date)}<small>{fixtures.length} shown</small></h2>}
        <div className="fm-group">
          <div className="fm-colhead" aria-hidden="true"><span>Kick-off</span><span>Match</span><span>Best odds: home, draw, away</span><span>Chance, margin removed</span><span>Last meetings</span><span /></div>
          {fixtures.map(f => <MatchRow key={`${f.id}-${focus?.id === f.id ? focus.kind ?? 'open' : 'default'}`} fixture={f} extras={extras} odds={oddsFor(f)} oddsReady={oddsReady} showDate={byMove} stale={stale} load={load} covered={covered} additional={additions[f.id] ?? 0} onExpand={onExpand} focused={focus?.id === f.id} initialKind={focus?.id === f.id ? focus.kind : undefined} />)}
        </div>
      </section>)}
    {visible.length > limit && <button type="button" className="fm-load-more" onClick={() => setLimit(limit + 16)}>Show next {Math.min(16, visible.length - limit)} fixtures <span>{visible.length - limit} remaining</span></button>}

    <p className="fm-fine">Results through {dateText(board.footballThrough)} {board.footballThrough.slice(0, 4)}{held > 0 && `, with ${held} still being checked`}. Manager records through {dateText(board.managerThrough)} {board.managerThrough.slice(0, 4)}. Fixtures checked {dateText(board.checkedAt)} at {timeText(board.checkedAt)}.</p>
  </section>;
}
