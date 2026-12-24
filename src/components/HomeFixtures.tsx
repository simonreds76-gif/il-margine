'use client';

import { useEffect, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import ToolEmblem from './ToolEmblem';
import H2HRecord from './H2HRecord';
import { FOOTBALL_ARCHIVE_DETAIL } from './FootballArchiveCoverage';
import FixturePhoto from './FixturePhoto';
import PlayerReturnsLinks from './PlayerReturnsLinks';
import PopularPlayers from './PopularPlayers';
import { homeLeagueLogos, tennisCompetition } from '@/lib/home-competition';
import { londonDay, upcomingHomeFixtures, type HomeFixture, type HomeHistory, type HomeFixturesData } from '@/lib/home-fixtures';
import { matchdayQuote } from '@/lib/tennis-matchday.mjs';
import { inTennisBreak, TENNIS_BREAK } from '@/lib/tennis-break';
import { useMatchOdds } from './match-odds/useMatchOdds';
import { ChanceBar, FormMarks, OddsBoxes, OddsPending, PlayerOdds } from './match-odds/MatchOdds';
import { currentOdds, type MatchOddsBoard } from '@/lib/match-odds';
import './home-fixtures.css';

function Portrait({ src, person = false }: { src: string | null; person?: boolean }) {
  return <FixturePhoto src={src} className={`hf-portrait ${person ? 'hf-person' : ''}`} size={48} fallback={<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d={person ? 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 22v-4c0-6 16-6 16 0v4' : 'M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6z'} /></svg>} />;
}
function Record({ history, names }: { history: HomeHistory; names: string[] }) {
  return <H2HRecord results={history.results} meetings={history.meetings} names={names} />;
}
function Fixture({ fixture: f, tennis, now, board, ready }: { fixture: HomeFixture; tennis: boolean; now: number; board: MatchOddsBoard | null; ready: boolean }) {
  const odds = f.oddsKey ? currentOdds(board, { ...f.oddsKey, kickoff: f.start }, now) : null;
  const quote = tennis && f.quote ? matchdayQuote({ quote: f.quote, start: f.start }, new Date(now)) : null;
  const names: [string, string] = [f.sides[0].name, f.sides[1].name];
  const date = new Date(f.start);
  const day = londonDay(f.start) === londonDay(now) ? 'Today' : new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', weekday: 'short', day: 'numeric', month: 'short' }).format(date);
  const time = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' }).format(date);
  const competition = tennis ? tennisCompetition(f.competition) : { label: f.competition, country: null };
  const country = f.programme?.country ?? competition.country;
  const logo = f.programme ? null : tennis ? '/icons/markets/atp-logo-small-v1.webp' : homeLeagueLogos[f.competition];
  return <article data-singles-order={f.programme?.order} className={`hf-card ${tennis ? "hf-tennis" : ""}`}>
    <div className="hf-meta"><span className="hf-competition">
      {logo && <Image className={`hf-competition-logo ${tennis ? 'hf-atp-logo' : ''}`} src={logo} width={tennis ? 42 : 28} height={28} alt={tennis ? 'ATP' : ''} unoptimized />}
      <span className="hf-competition-name">{competition.label}</span>
      {country && <Image className="hf-venue-flag" src={`/flags/${country.code}.png`} width={20} height={14} alt={country.name} title={`Played in ${country.name}`} unoptimized />}
    </span>{f.programme ? <span>{day} · {f.programme.order === 1 ? '1st' : '2nd'} singles</span> : <time dateTime={f.start}>{day} · {time}</time>}</div>
    <div className="hf-opponents">{f.sides.map((s, i) => <div className="hf-side" key={`${f.id}-${i}`}><Portrait key={s.image} src={s.image} person={tennis} /><h4>{s.name}</h4></div>)}<span className="hf-versus" aria-hidden="true">vs</span></div>
    {f.oddsKey && <div className="hf-odds">{odds ? <><OddsBoxes odds={odds} names={names} labels /><ChanceBar odds={odds} names={names} /></> : <OddsPending ready={ready} />}</div>}
    {quote && <div className="hf-odds"><PlayerOdds odds={quote.odds} names={names} book={quote.bookmaker} /></div>}
    {tennis ? <div className="hf-history"><span className="hf-kicker">Player head to head</span><Record history={f.history} names={names} /></div>
      : <p className="hf-meetings">{f.history.meetings && f.history.results ? <>{f.history.last && <FormMarks results={f.history.last} />}<span><span className="sr-only">{names[0]}: </span>{f.history.meetings} meeting{f.history.meetings === 1 ? '' : 's'} · {f.history.results[0]}W {f.history.results[1]}D {f.history.results[2]}L</span></> : <span>No past meetings in our archive</span>}</p>}
    {tennis && <PlayerReturnsLinks className="hf-returns" players={f.sides.map(s => s.returns)} />}
    <div className="hf-actions"><Link prefetch={false} href={f.href ?? '/tennis-matchday'} aria-label={`${tennis ? 'Compare' : 'Odds and history for'} ${f.sides.map(s => s.name).join(' and ')}`}><ToolEmblem small name={tennis ? 'matchup' : 'football'} />{tennis ? f.href ? 'Compare players' : 'View tennis fixtures' : 'All odds and history'}<span aria-hidden="true">↗</span></Link></div>
  </article>;
}
export default function HomeFixtures() {
  const [data, setData] = useState<HomeFixturesData | null>(null);
  const [failed, setFailed] = useState(false);
  const [now, setNow] = useState<number | null>(null);
  const { board, ready } = useMatchOdds();
  useEffect(() => {
    const controller = new AbortController();
    const initial = setTimeout(() => setNow(Date.now()), 0);
    const clock = setInterval(() => setNow(Date.now()), 60000);
    fetch('/api/home-fixtures', { signal: controller.signal }).then(r => { if (!r.ok) throw new Error('Unavailable'); return r.json(); }).then(setData).catch(e => { if (e.name !== 'AbortError') setFailed(true); });
    return () => { controller.abort(); clearTimeout(initial); clearInterval(clock); };
  }, []);
  return <section className="hf-section" id="matchups" aria-labelledby="hf-title"><div className="hf-container">
    <div className="hf-heading"><div><h2 id="hf-title">Next matches, best odds</h2><p>The best UK odds, the chance behind them and what happened last time.</p></div><Link prefetch={false} href="/tools">All tools <span aria-hidden="true">↗</span></Link></div>
    <nav className="hf-jump" aria-label="Choose a sport"><a href="#home-football">Football ↓</a><a href="#home-tennis">Tennis ↓</a></nav>
    <div className="hf-sports">{(['football', 'tennis'] as const).map(sport => {
      const feed = data?.[sport];
      const fixtures = feed && now ? upcomingHomeFixtures(sport === 'tennis' ? { ...feed, fixtures: feed.fixtures.filter(f => f.tour === 'ATP') } : feed, now, sport === 'tennis' ? Math.max(2, feed.fixtures.filter(f => f.programme?.day === londonDay(now)).length) : 3) : [];
      const loading = !failed && (!data || !now);
      const stale = feed?.expiresAt && now && Date.parse(feed.expiresAt) <= now;
      const title = fixtures.length && now && londonDay(fixtures[0].start) === londonDay(now) ? `Today's ${sport}` : sport === 'football' ? 'Next league fixtures' : 'Next tennis matches';
      const href = sport === 'football' ? '/football-atlas/fixtures' : '/tennis-matchday';
      return <div className="hf-sport" id={`home-${sport}`} key={sport}><div className="hf-sport-heading"><ToolEmblem name={sport === 'football' ? 'matchday' : 'tennis-matchday'} /><div><h3>{title}</h3><span>{sport === 'football' ? 'Five major domestic leagues' : 'Men’s singles'}</span></div><Link prefetch={false} href={href} aria-label={`All ${sport} fixtures`}>View all ↗</Link></div>

        <div className="hf-cards" aria-busy={loading}>{loading ? <><div className="hf-empty hf-skeleton" role="status">Loading upcoming fixtures…</div><div className="hf-empty hf-skeleton" aria-hidden="true" /></> : fixtures.length ? fixtures.map(f => <Fixture key={f.id} fixture={f} tennis={sport === 'tennis'} now={now!} board={board} ready={ready} />) : <div className="hf-empty"><ToolEmblem small name={sport} /><h4>{sport === 'tennis' && inTennisBreak(now) ? TENNIS_BREAK.title : failed || stale || !feed?.checkedAt ? 'Fixtures are on their way' : 'No upcoming matches right now'}</h4><p>{sport === 'tennis' && inTennisBreak(now) ? TENNIS_BREAK.text : 'Previous meetings are still available in Return Atlas.'}</p><Link prefetch={false} href={sport === 'football' ? '/football-atlas' : '/return-atlas'}>Explore historical returns ↗</Link></div>}</div>
        {sport === 'tennis' && <div className="hf-players"><PopularPlayers /></div>}
        {sport === 'football' && <p className="hf-coverage">{board && <>Best of 11 UK bookmakers, checked {new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' }).format(new Date(board.checkedAt))}. The arrow is the move since opening. 18+. </>}Meetings are league matches since 2012/13. {FOOTBALL_ARCHIVE_DETAIL}</p>}
        {feed?.checkedAt && <p className="hf-freshness">Updated {new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(new Date(feed.checkedAt))} · UK times</p>}
      </div>;
    })}</div><p className="hf-coverage">Records cover meetings in our archive, across all venues. Open the matchup for dates, price coverage and returns.</p>
  </div></section>;
}
