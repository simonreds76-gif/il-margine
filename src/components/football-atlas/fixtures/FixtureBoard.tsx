'use client';

import Image from 'next/image';
import ResearchIcon from '@/components/ResearchIcon';
import H2HRecord from '@/components/H2HRecord';
import FixturePhoto from '@/components/FixturePhoto';
import { priceBasisLabel } from '../football-core';
import Link from 'next/link';
import { researchClubSlug } from '@/lib/football-research-links';
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { Club, EvidencePayload, EvidenceRow, FixtureBoard as Board, FixtureCard, RecordSummary, FixtureEvidence } from './types';
import { managerRowsForMode } from './reviewed-coaches';
import { bothPositiveOutcomes, matchesHistoryFilter, type HistoryFilter, type OutcomeFilter } from './history-filter';
import { useMatchOdds } from '@/components/match-odds/useMatchOdds';
import { BookMark, ChanceBar, FormMarks, Move, OddsBoxes, OddsPending } from '@/components/match-odds/MatchOdds';
import { biggestMove, currentOdds, MOVE_MINIMUM, moveOf, type MatchOdds } from '@/lib/match-odds';
import type { MatchdayExtras, SeasonRecord, TeamSeason } from './extras';

/* Football Matchday: today's match first, history behind it.
   Each row shows the best UK odds, the win chance behind them and the last
   meetings. An opened match has four tabs: odds, past meetings with their
   ROI, the season so far, and the players. The past-return calculations,
   filters, expiry rule, deep links and evidence request are the original
   ones. Recorded prices are historical; current odds come only from the
   match odds file and are never mixed with them. */

const leagues: Record<string, string> = { 'premier-league': 'Premier League', 'serie-a': 'Serie A', 'la-liga': 'La Liga', bundesliga: 'Bundesliga', 'ligue-1': 'Ligue 1', championship: 'Championship' };
const leagueLogo = (key: string) => `/league-logos/${key === 'premier-league' ? 'epl' : key}.png`;
const number = (n: number, digits = 1) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(digits)}`;
const dayFormatter = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit' });
const dayKey = (value: string | number) => dayFormatter.format(new Date(value));
const dateFormatter = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', day: 'numeric', month: 'short' });
const dateText = (value: string) => dateFormatter.format(new Date(value.length === 10 ? `${value}T12:00:00Z` : value));
const clockFormatter = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' });
const clockText = (value: string) => clockFormatter.format(new Date(value));
const timeFormatter = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' });
const timeText = (value: string) => timeFormatter.format(new Date(value));
const offsetDay = (value: string, days: number) => new Date(Date.parse(`${value}T12:00:00Z`) + days * 86400000).toISOString().slice(0, 10);
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

function Icon({ name }: { name: 'calendar' | 'manager' | 'club' | 'link' | 'arrow' | 'search' | 'clock' | 'chevron' | 'filter' }) {
  if (name === 'manager' || name === 'club' || name === 'calendar') return <ResearchIcon name={name === 'manager' ? 'managers' : name === 'club' ? 'football' : 'matchday'} width={18} height={18}/>;
  const paths = { link: 'm10 14 4-4M9 16l-2 2a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m2 0 2-2a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0', arrow: 'M4 12h16m-6-6 6 6-6 6', search: 'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14m5 12 6 6', clock: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20m0 4v6l4 2', chevron: 'm6 9 6 6 6-6', filter: 'M4 7h16M7 12h10M10 17h4' };
  return <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

function Photo({ src }: { src: string | null }) {
  return <FixturePhoto src={src} className="fm-crest" size={48} fallback={<Icon name="club" />} />;
}

function Side({ club, side }: { club: Club; side: 'Home' | 'Away' }) {
  return <span className="fm-side"><Photo src={club.crest} /><strong><span className="sr-only">{side}: </span>{club.name}</strong></span>;
}

// Opened fixture: result count and past return side by side for each outcome, nothing hidden.
function RecordBlock({ kind, record, unavailable, stale, paired, names, covered }: { kind: 'Managers' | 'Clubs'; record: RecordSummary; unavailable: boolean; stale: boolean; paired: number[]; names: string[]; covered: boolean }) {
  const meetings = record.meetings ?? record.count;
  const returns = record.outcomes.map((outcome, i) => <span className="fm-return" data-positive={outcome.positive && !stale && !unavailable} data-short={record.count < 3} key={i}>
    <strong>{unavailable || outcome.roi === null ? '—' : `${number(outcome.roi)}%`}<small> past ROI</small></strong>
    <span>{unavailable ? 'Not matched' : !record.count ? 'No prices' : `${number(outcome.profit, 2)}u`}</span>
    {paired.includes(i) && <span className="fm-return-both">Both positive</span>}
  </span>);
  return <section className="fm-record" aria-label={`${kind} head to head`}>
    <div className="fm-record-head"><Icon name={kind === 'Managers' ? 'manager' : 'club'} /><h3>{kind === 'Managers' ? 'Manager' : 'Club'} head to head</h3>
      {!unavailable && record.count > 0 && record.count < 6 && <small>{record.count < 3 ? 'Short history' : 'Few meetings'}</small>}
    </div>
    <p className="fm-record-scope">{kind === 'Clubs' ? 'These two clubs · home & away, both venues' : `${names[0]} v ${names[1]} · across clubs, home & away`}</p>
    <H2HRecord compact showCoverage={false} coverageLabel={covered && kind === 'Clubs' ? 'covered leagues only' : 'top-five leagues only'} results={unavailable ? null : record.results ?? null} meetings={unavailable ? null : meetings} names={names} details={kind === 'Managers' && record.count === 0 ? undefined : returns} />
    <p className="fm-record-coverage">
      {!unavailable && meetings > 0 && <strong>{plural(meetings, 'meeting')} · {record.count} with odds{record.firstDate && record.lastDate && <> · {record.firstDate.slice(0, 4)}{record.firstDate.slice(0, 4) === record.lastDate.slice(0, 4) ? '' : ` to ${record.lastDate.slice(0, 4)}`}</>}</strong>}
      <span>{covered ? (kind === 'Managers' ? 'Top-five leagues only · since 2012/13' : 'Top five + Championship · since 2012/13') : 'Top-five leagues only · since 2012/13'}</span>
    </p>
  </section>;
}

/* One optional evidence list. Club meetings and manager meetings are separate
   lists: each opens and closes on its own, and both can be open at once. */
function Meetings({ kind, fixture: f, rows, loading, error, retry, unavailable, open, onToggle }: {
  kind: 'clubs' | 'managers'; fixture: FixtureCard; rows: EvidenceRow[] | null; loading: boolean; error: string; retry: () => void; unavailable: boolean; open: boolean; onToggle: (open: boolean) => void;
}) {
  const summary = f[kind];
  const hasReturns = kind === 'clubs' || summary.count > 0;
  const [selectedMode, setMode] = useState<'returns' | 'results'>('returns');
  const mode = hasReturns ? selectedMode : 'results';
  const [outcome, setOutcome] = useState(0);
  const [limit, setLimit] = useState(10);
  const selected = summary.outcomes[outcome];
  const displayedRows = kind === 'managers' && rows ? managerRowsForMode(rows, mode) : rows;
  const labels = [f.home.name, 'The draw', f.away.name];
  const sides = kind === 'clubs' ? [f.home.name, f.away.name] : [f.home.manager?.name ?? 'the home manager', f.away.manager?.name ?? 'the away manager'];
  const noun = kind === 'managers' ? 'manager meetings' : 'club meetings';
  return <details className="fm-meetings" open={open} onToggle={e => onToggle(e.currentTarget.open)}>
    <summary><Icon name={kind === 'managers' ? 'manager' : 'club'} /><span><span className="fm-show">Show</span><span className="fm-hide">Hide</span> {noun}</span><small>{summary.meetings ?? summary.count}</small><span className="fm-chev"><Icon name="chevron" /></span></summary>
    <div className="fm-meetings-body">
      <p className="fm-orientation">{kind === 'managers' ? `The ${f.home.name} column follows ${f.home.manager?.name ?? 'the home manager'} across clubs and venues. The ${f.away.name} column follows ${f.away.manager?.name ?? 'the away manager'}.` : `The ${f.home.name} column follows ${f.home.name} in every meeting, including when they played away.`} The list shows each match’s actual home and away teams.</p>
      <div className="fm-meetings-bar">
        {hasReturns && <div className="fm-seg" role="group" aria-label={`Detail shown for ${noun}`}>
          <button type="button" aria-pressed={mode === 'returns'} onClick={() => setMode('returns')}>Prices &amp; returns</button>
          <button type="button" aria-pressed={mode === 'results'} onClick={() => setMode('results')}>Results only</button>
        </div>}
        {mode === 'returns' && <label className="fm-select">1u on<select value={outcome} onChange={e => setOutcome(Number(e.target.value))}>{labels.map((label, i) => <option key={i} value={i}>{label}{i !== 1 && kind === 'managers' ? ' manager’s team' : ''}</option>)}</select></label>}
      </div>

      {mode === 'returns' && summary.count > 0 && <>
        <p className="fm-detail-profit">{labels[outcome]}{outcome !== 1 && kind === 'managers' ? ' manager’s team' : ''}: <strong>{number(selected.roi ?? 0)}% ROI · {number(selected.profit, 2)}u</strong> from {summary.count} priced meetings.</p>
        <div className="fm-stats"><div><span>Result frequency</span><strong>{kind === 'managers' ? selected.wins : summary.results?.[outcome] ?? selected.wins} of {kind === 'managers' ? summary.count : summary.meetings ?? summary.count}</strong></div><div><span>Expected by the odds</span><strong>{selected.expectedWins.toFixed(1)} of {summary.count}</strong></div><div><span>Without biggest win</span><strong>{selected.withoutBest === null ? 'No winning bet' : `${number(selected.withoutBest, 2)}u`}</strong></div></div>
        <p className="fm-small">{dateText(summary.firstDate!)} {summary.firstDate!.slice(0, 4)} to {dateText(summary.lastDate!)} {summary.lastDate!.slice(0, 4)}. The odds-based figure adds the chances implied by each match’s prices after removing the margin. These are prices recorded before past matches, not current odds.</p>
      </>}

      {loading && <p className="fm-note" role="status">Loading the match history…</p>}
      {error && <p className="fm-note" role="alert">{error} <button type="button" onClick={retry}>Retry</button></p>}
      {displayedRows && (displayedRows.length ? <>
        <p className="fm-ledger-key" aria-hidden="true"><span><i data-side="0" />{sides[0]} won</span><span><i data-side="1" />Draw</span><span><i data-side="2" />{sides[1]} won</span></p>
        {mode === 'returns' && <div className="fm-ledger-heading" aria-hidden="true"><span>Meeting</span><span>Price</span><span>Return</span></div>}
        <ol className="fm-ledger" data-mode={mode}>{displayedRows.slice(0, limit).map(r => {
          // Read from the recorded score: which of today's two sides won that meeting.
          const won = r.score[0] === r.score[1] ? 1 : (r.score[0] > r.score[1]) === r.firstWasHome ? 0 : 2;
          return <li key={r.id}>
            <i className="fm-dot" data-side={won} aria-hidden="true" />
            <div>
              <small>{dateText(r.date)} {r.date.slice(0, 4)} · {r.league === 'championship' ? 'Championship' : leagues[r.league]}</small>
              <strong><span data-won={r.score[0] > r.score[1]}>{r.home}</span> <b>{r.score[0]} : {r.score[1]}</b> <span data-won={r.score[1] > r.score[0]}>{r.away}</span></strong>
              <span className="sr-only">{won === 1 ? 'Draw.' : `${sides[won === 0 ? 0 : 1]} won.`} </span>
              {mode === 'returns' && <small>{outcome === 1 ? 'Back draw' : `Back ${outcome === 0 ? (r.firstWasHome ? r.home : r.away) : (r.firstWasHome ? r.away : r.home)}`} · {!r.odds ? 'No recorded odds' : priceBasisLabel(r.basis)}</small>}
            </div>
            {mode === 'returns' && <>
              <span>{r.odds ? r.odds[outcome].toFixed(2) : 'Unavailable'}</span>
              <span className={(r.profits?.[outcome] ?? 0) > 0 ? 'fm-mint' : ''}>{r.profits ? `${number(r.profits[outcome], 2)}u` : 'Excluded from ROI'}</span>
            </>}
          </li>;
        })}</ol>
        {displayedRows.length > limit && <button type="button" className="fm-more" onClick={() => setLimit(limit + 20)}>Show more {noun}</button>}
      </> : <p className="fm-note">{kind === 'managers' && unavailable ? 'We are checking the manager identity before calculating this record. Club history is available separately.' : 'No verified meetings in the covered league archive.'}</p>)}
    </div>
  </details>;
}

type Tab = 'odds' | 'meetings' | 'season' | 'players';
const per = (goals: number, played: number) => played ? (goals / played).toFixed(1) : '0.0';
const record = (r: SeasonRecord) => `${r.w}W ${r.d}D ${r.l}L`;

function OddsTab({ odds, names }: { odds: MatchOdds; names: [string, string] }) {
  const sides = [names[0], 'Draw', names[1]];
  return <>
    <div className="fm-offers">{odds.top.map((offers, i) => <div key={i}>
      <h3>{sides[i]}<Move value={moveOf(odds, i)} /></h3>
      <ol>{offers.map((offer, rank) => <li key={offer.book} data-best={rank === 0}><BookMark book={offer.book} named /><b>{offer.odds.toFixed(2)}</b></li>)}</ol>
    </div>)}</div>
    <p className="fm-method">Best of {odds.books} UK bookmakers, last read {dateText(odds.readAt)} at {timeText(odds.readAt)}. Odds change, so check them with the bookmaker. The arrow shows how far the market has moved since opening: green is shorter, amber is longer. 18+ <a href="https://www.gambleaware.org" target="_blank" rel="noopener noreferrer">GambleAware</a></p>
  </>;
}

function SeasonTab({ fixture: f, season }: { fixture: FixtureCard; season: { home?: TeamSeason; away?: TeamSeason; label: string } }) {
  const { home, away } = season;
  if (!home || !away) return <p className="fm-note">No league matches recorded for one of these clubs yet.</p>;
  const rows: [string, ReactNode, ReactNode][] = [
    ['Last five', <FormMarks key="h" results={home.last} />, <FormMarks key="a" results={away.last} />],
    ['All league matches', record(home.all), record(away.all)],
    ['At home, away from home', record(home.home), record(away.away)],
    ['Goals a match', per(home.all.gf, home.all.p), per(away.all.gf, away.all.p)],
    ['Conceded a match', per(home.all.ga, home.all.p), per(away.all.ga, away.all.p)],
  ];
  return <>
    <table className="fm-compare"><caption className="sr-only">League season so far</caption><thead><tr><th scope="col">{f.home.name}</th><td /><th scope="col">{f.away.name}</th></tr></thead>
      <tbody>{rows.map(([label, a, b]) => <tr key={label}><td>{a}</td><th scope="row">{label}</th><td>{b}</td></tr>)}</tbody></table>
    <div className="fm-links">{[f.home, f.away].map(club => { const slug = researchClubSlug(f.league, club.name); return slug && <Link key={club.name} href={`/football-atlas/clubs/${slug}`} prefetch={false}>{club.name}: shots, xG and players</Link>; })}</div>
  </>;
}

function PlayersTab({ fixture: f, extras }: { fixture: FixtureCard; extras: MatchdayExtras }) {
  const lab = extras.lab[f.id];
  return <>
    <div className="fm-players">{[f.home, f.away].map((club, i) => {
      const penalty = extras.penalties[club.name], scorers = lab?.scorers[i] ?? [];
      return <section key={club.name}><h3>{club.name}</h3>
        <dl>
          <div><dt>Penalties</dt><dd>{penalty ? <Link href={penalty.href} prefetch={false}>{penalty.first}</Link> : 'Not listed'}{penalty?.second && <small>then {penalty.second}</small>}</dd></div>
          {scorers.length > 0 && <div><dt>Likeliest scorers, fair odds</dt><dd><ul>{scorers.map(p => <li key={p.name}>{p.name}<b>{p.fair.toFixed(2)}</b></li>)}</ul></dd></div>}
        </dl>
      </section>;
    })}</div>
    {lab ? <div className="fm-links"><Link href={lab.href} prefetch={false}>Line-ups, player form and scorer odds</Link></div>
      : <p className="fm-method">Line-ups and scorer odds appear here when the Fair Odds Lab opens this match, usually two to three days before kick-off.</p>}
  </>;
}

function MatchRow({ fixture: f, extras, odds, oddsReady, stale, load, initialKind, covered, additional, onExpand, showDate }: { fixture: FixtureCard; extras: MatchdayExtras; odds: MatchOdds | null; oddsReady: boolean; stale: boolean; load: () => Promise<EvidencePayload>; initialKind?: 'managers' | 'clubs'; covered: boolean; additional: number; onExpand: () => void; showDate: boolean }) {
  const [evidence, setEvidence] = useState<FixtureEvidence | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  // Open states live here, set once from the deep link. After that only the visitor changes them,
  // so a list they close stays closed through every later re-render.
  const [open, setOpen] = useState(Boolean(initialKind));
  const [clubsOpen, setClubsOpen] = useState(initialKind === 'clubs');
  const [managersOpen, setManagersOpen] = useState(initialKind === 'managers');
  const unavailable = f.managerHistory !== 'matched';
  const paired = bothPositiveOutcomes(f, stale);
  const clubNames = [f.home.name, f.away.name];
  const managerNames = [f.home.manager?.name ?? 'Manager unconfirmed', f.away.manager?.name ?? 'Manager unconfirmed'];
  async function openEvidence() {
    if (evidence || loading) return;
    setLoading(true); setError('');
    try { const data = await load(); if (!data.fixtures[f.id]) throw new Error(); setEvidence(data.fixtures[f.id]); }
    catch { setError('The match list could not load. Please try again.'); }
    finally { setLoading(false); }
  }
  // The shared evidence file is requested only when a meetings list is opened.
  const toggleList = (set: (value: boolean) => void) => (next: boolean) => { set(next); if (next) void openEvidence(); };
  const [picked, setTab] = useState<Tab | null>(initialKind ? 'meetings' : null);
  const tab: Tab = picked === 'odds' && !odds ? 'meetings' : picked ?? (odds ? 'odds' : 'meetings');
  const names: [string, string] = [f.home.name, f.away.name];
  const form = extras.form[f.id], results = f.clubs.results, meetings = f.clubs.meetings ?? f.clubs.count;
  const tabs: [Tab, string][] = [...(odds ? [['odds', 'Odds'] as [Tab, string]] : []), ['meetings', 'Past meetings'], ['season', 'This season'], ['players', 'Scorers and penalties']];
  return <article className="fm-row" style={{ scrollMarginTop: 100 }} id={f.id} aria-label={`${f.home.name} versus ${f.away.name}`}>
    <details open={open} onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>
        <span className="fm-rowgrid">
          <span className="fm-when">
            <time dateTime={f.kickoff}>{timeText(f.kickoff)}</time>
            {showDate && <span className="fm-date">{dateText(f.kickoff)}</span>}
            <span className="fm-comp" title={`${leagues[f.league]} · Round ${f.round}`}><Image src={leagueLogo(f.league)} alt="" width={16} height={16} unoptimized /><span aria-hidden="true">R{f.round}</span><span className="sr-only">{leagues[f.league]}, round {f.round}. </span></span>
          </span>
          <span className="fm-sides"><Side club={f.home} side="Home" /><Side club={f.away} side="Away" /></span>
          <span className="fm-odds">{odds ? <OddsBoxes odds={odds} names={names} /> : <OddsPending ready={oddsReady} />}</span>
          <span className="fm-chance">{odds && <ChanceBar odds={odds} names={names} />}</span>
          <span className="fm-last">{meetings === 0 || !results ? <small>No past meetings in our archive</small> : <>
            {form && !(covered && additional > 0) && <FormMarks results={form.last} />}
            <small><span className="sr-only">{f.home.name}: </span>{plural(meetings, 'meeting')} · {results[0]}W {results[1]}D {results[2]}L</small>
          </>}</span>
          <span className="fm-chev"><Icon name="chevron" /></span>
          <span className="sr-only">Open or close odds, past meetings, season and players.</span>
        </span>
      </summary>

      {open && <div className="fm-panel">
        <div className="fm-tabs" role="group" aria-label={`${f.home.name} v ${f.away.name}`}>{tabs.map(([key, label]) => <button type="button" key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>{label}</button>)}</div>
        {tab === 'odds' && odds && <OddsTab odds={odds} names={names} />}
        {tab === 'season' && <SeasonTab fixture={f} season={{ home: extras.season.teams[f.home.name], away: extras.season.teams[f.away.name], label: extras.season.label }} />}
        {tab === 'players' && <PlayersTab fixture={f} extras={extras} />}
        {tab === 'meetings' && <>
        {form && !(covered && additional > 0) && <p className="fm-goals"><b>{form.goals.toFixed(1)}</b> goals a match · over 2.5 in <b>{form.over} of {form.n}</b> · both scored in <b>{form.both} of {form.n}</b></p>}
        <div className="fm-records">
          <RecordBlock covered={covered && additional > 0} kind="Clubs" record={f.clubs} unavailable={false} stale={stale} paired={paired} names={clubNames} />
          {!unavailable && <RecordBlock covered={covered} kind="Managers" record={f.managers} unavailable={false} stale={stale} paired={paired} names={managerNames} />}
        </div>
        <p className="fm-method">Past ROI: 1u on the named side or the draw in every meeting with odds, at the price recorded before that match. Past prices, not current odds, and not a prediction. <a href="#fixture-guide">How to read it ↗</a></p>
        <p className="fm-context">
          <span><Icon name="link" />{unavailable ? 'Manager comparison pending' : f.shared ? `${f.shared} priced meeting${f.shared === 1 ? '' : 's'} in both records` : 'No shared meetings'}</span>
          {paired.length > 0 && <span className="fm-aligned">Both positive: {paired.map(i => [`${f.home.name} win`, 'draw', `${f.away.name} win`][i]).join(', ')}</span>}
          {paired.length > 0 && <span>{f.managers.count - f.shared} manager only · {f.clubs.count - f.shared} club only</span>}
          {!covered && additional > 0 && <button type="button" className="fm-expand" onClick={onExpand}>+{additional} Championship meetings · Include them ↗</button>}
        </p>

        <div className="fm-evidence">
          <Meetings kind="clubs" fixture={f} rows={evidence ? evidence.clubs : null} loading={loading} error={error} retry={() => void openEvidence()} unavailable={unavailable} open={clubsOpen} onToggle={toggleList(setClubsOpen)} />
          {!unavailable && <Meetings kind="managers" fixture={f} rows={evidence ? evidence.managers : null} loading={loading} error={error} retry={() => void openEvidence()} unavailable={false} open={managersOpen} onToggle={toggleList(setManagersOpen)} />}
        </div>

        <div className="fm-links"><Link href={covered ? '/football-atlas?scope=covered' : '/football-atlas'} prefetch={false}>Club returns</Link><Link href="/manager-atlas" prefetch={false}>Manager returns</Link></div>
        </>}
      </div>}
    </details>
  </article>;
}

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
  const [focus, setFocus] = useState<{ id: string; kind: 'clubs' | 'managers' } | null>(null);
  // Presentation state only: phone disclosures for search and secondary filters.
  const [searchOpen, setSearchOpen] = useState(false), [filtersOpen, setFiltersOpen] = useState(false);
  const searchId = useId();
  useEffect(() => { const params = new URLSearchParams(window.location.search); const id = params.get('fixture'); if (!id || !board.fixtures.some(f => f.id === id)) return; const timer = setTimeout(() => setFocus({ id, kind: params.get('history') === 'clubs' ? 'clubs' : 'managers' }), 0); return () => clearTimeout(timer); }, [board.fixtures]);
  useEffect(() => { if (!focus) return; const frame = requestAnimationFrame(() => document.getElementById(focus.id)?.scrollIntoView({ block: 'start' })); return () => cancelAnimationFrame(frame); }, [focus]);
  const request = useRef<{ version: string; promise: Promise<EvidencePayload> } | null>(null);
  useEffect(() => { const initial = setTimeout(() => setNow(Date.now()), 0); const tick = setInterval(() => setNow(Date.now()), 60000); return () => { clearTimeout(initial); clearInterval(tick); }; }, []);
  function load() {
    if (!request.current || request.current.version !== board.version) {
      const version = board.version;
      const promise = fetch(board.evidenceUrl).then(async response => {
        if (!response.ok) throw new Error();
        const data = await response.json() as EvidencePayload;
        if (data.version !== version) throw new Error();
        return data;
      }).catch(error => { if (request.current?.version === version) request.current = null; throw error; });
      request.current = { version, promise };
    }
    return request.current.promise;
  }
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
        <p className="fm-count" aria-live="polite">{league !== 'all' && !focus && <>{leagues[league]} · </>}<strong>{visible.length}</strong>{history !== 'all' && <> of {candidates.length}</>} fixture{visible.length === 1 ? '' : 's'} <span>{focus ? '· selected matchup' : `· ${dateText(start)} to ${dateText(end)}`}</span></p>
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
          {fixtures.map(f => <MatchRow key={`${board.version}-${f.id}-${focus?.kind ?? 'default'}`} fixture={f} extras={extras} odds={oddsFor(f)} oddsReady={oddsReady} showDate={byMove} stale={stale} load={load} covered={covered} additional={additions[f.id] ?? 0} onExpand={onExpand} initialKind={focus?.id === f.id ? focus.kind : undefined} />)}
        </div>
      </section>)}
    {visible.length > limit && <button type="button" className="fm-load-more" onClick={() => setLimit(limit + 16)}>Show next {Math.min(16, visible.length - limit)} fixtures <span>{visible.length - limit} remaining</span></button>}

    <details className="fm-about"><summary>About this board</summary>
      <p><strong>Odds</strong> are the best available among 11 UK bookmakers when we last read them. A match shows none if they are too old to trust. The arrow is the market move since opening, measured at one source. The chance is what the market implies once the bookmaker margin is removed.</p>
      <p><strong>Club past ROI</strong> follows these two teams, home and away, whoever was in charge. <strong>Manager past ROI</strong> follows these two coaches across clubs and venues, not their current clubs’ history. Both use a fixed 1u stake at recorded prematch prices. Pinnacle is the primary benchmark; reviewed bet365 fallbacks are labelled in the match list. Results without odds stay in the list and are excluded from ROI. A green figure marks a positive past ROI from at least three priced meetings. Past returns are not a prediction. <a href="#fixture-guide">How to read the board ↗</a></p>
      <p>{held > 0 ? 'Latest recorded club fixture' : 'Club history through'} <strong>{dateText(board.footballThrough)} {board.footballThrough.slice(0, 4)}</strong>{held > 0 && <> · {held} result{held === 1 ? '' : 's'} still being checked</>}. Latest verified manager fixture <strong>{dateText(board.managerThrough)} {board.managerThrough.slice(0, 4)}</strong>. Fixtures checked {dateText(board.checkedAt)} at {clockText(board.checkedAt)}.</p>
    </details>
  </section>;
}
