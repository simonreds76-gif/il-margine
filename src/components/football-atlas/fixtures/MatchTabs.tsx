'use client';

import Link from 'next/link';
import { useEffect, useState, type ReactNode } from 'react';
import { BookMark, FormMarks, Move } from '@/components/match-odds/MatchOdds';
import { oddsHash } from '@/lib/calculator/football';
import { researchClubSlug } from '@/lib/football-research-links';
import { moveOf, wholeChances, type MatchOdds } from '@/lib/match-odds';
import { priceBasisLabel } from '../football-core';
import { Crest, dateText, Face, Icon, leagues, number, plural, timeText } from './board-text';
import type { MatchdayExtras, MeetingForm, SeasonRecord, TeamSeason } from './extras';
import type { EvidencePayload, FixtureCard, FixtureEvidence } from './types';

/* What an opened match shows under its poster. "0", "1" and "2" are today's home side, the draw and
   today's away side throughout; the two clubs' own colours arrive as --a and --b. */

type Outcome = 0 | 1 | 2;
const outcomes: Outcome[] = [0, 1, 2];
function OutcomeMark({ fixture: f, side, faces = false }: { fixture: FixtureCard; side: Outcome; faces?: boolean }) {
  if (side === 1) return <span className="fm-x" aria-hidden="true">X</span>;
  const club = side === 0 ? f.home : f.away;
  return faces ? <Face src={club.manager?.portrait ?? null} /> : <Crest src={club.crest} />;
}

export function OddsTab({ fixture: f, odds }: { fixture: FixtureCard; odds: MatchOdds }) {
  const chance = wholeChances(odds.chance), names = [f.home.name, 'Draw', f.away.name];
  return <>
    <div className="fm-offers">{outcomes.map(i => {
      const [best, ...others] = odds.top[i];
      return <section key={i} data-side={i} aria-label={`${names[i]}: best odds`}>
        <h3><OutcomeMark fixture={f} side={i} /><span>{names[i]}<small>{chance[i]}% chance</small></span></h3>
        <p className="fm-best"><b>{best.odds.toFixed(2)}</b><BookMark book={best.book} named /></p>
        <div className="fm-others">{others.map(offer => <span key={offer.book}><BookMark book={offer.book} /><b>{offer.odds.toFixed(2)}</b></span>)}<Move value={moveOf(odds, i)} /></div>
      </section>;
    })}</div>
    <p className="fm-links"><Link href={`/calculator/football${oddsHash(outcomes.map(i => odds.top[i][0].odds))}`} prefetch={false}>Work out double chance and draw no bet</Link></p>
    <p className="fm-fine">Best of {odds.books} UK bookmakers, read {dateText(odds.readAt)} at {timeText(odds.readAt)}. The arrow is the market move since opening. Check the odds with the bookmaker before you bet. 18+ <a href="https://www.gambleaware.org" target="_blank" rel="noopener noreferrer">GambleAware</a></p>
  </>;
}

/** Filled pips: how many of the meetings had it. */
function Pips({ n, of }: { n: number; of: number }) {
  return of > 20 ? null : <span className="fm-pips" aria-hidden="true">{Array.from({ length: of }, (_, i) => <i key={i} data-on={i < n} />)}</span>;
}

type Kind = 'clubs' | 'managers';
export function MeetingsTab({ fixture: f, form, stale, paired, covered, additional, load, onExpand, initialKind }: {
  fixture: FixtureCard; form: MeetingForm | undefined; stale: boolean; paired: number[]; covered: boolean; additional: number; load: () => Promise<EvidencePayload>; onExpand: () => void; initialKind?: Kind;
}) {
  const matched = f.managerHistory === 'matched';
  const [picked, setKind] = useState<Kind>(initialKind ?? 'clubs');
  const kind = matched ? picked : 'clubs';
  const [outcome, setOutcome] = useState<Outcome>(0);
  const [limit, setLimit] = useState(6);
  const [evidence, setEvidence] = useState<FixtureEvidence | null>(null);
  const [failed, setFailed] = useState(false), [attempt, setAttempt] = useState(0);
  // One shared file holds every meeting. It is read once a visitor looks at this tab.
  useEffect(() => {
    let live = true;
    load().then(data => { if (!data.fixtures[f.id]) throw new Error(); if (live) { setEvidence(data.fixtures[f.id]); setFailed(false); } }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [load, f.id, attempt]);

  const record = f[kind], meetings = record.meetings ?? record.count, results = record.results ?? record.outcomes.map(o => o.wins);
  const managers = [f.home.manager?.name ?? 'the home manager', f.away.manager?.name ?? 'the away manager'];
  const names = kind === 'clubs' ? [f.home.name, 'Draw', f.away.name] : [managers[0], 'Draw', managers[1]];
  const chosen = record.outcomes[outcome], rows = evidence?.[kind] ?? null;
  const crests: Record<string, string | null> = { [f.home.name]: f.home.crest, [f.away.name]: f.away.crest };
  const bases = [...new Set((rows ?? []).filter(r => r.odds).map(r => priceBasisLabel(r.basis)))];
  const wider = covered && additional > 0 && kind === 'clubs';
  return <>
    {matched && <div className="fm-switch" role="group" aria-label="Whose meetings">{(['clubs', 'managers'] as const).map(key => <button type="button" key={key} aria-pressed={kind === key} onClick={() => { setKind(key); setLimit(6); }}>
      <span className="fm-duo">{key === 'clubs' ? <><Crest src={f.home.crest} /><Crest src={f.away.crest} /></> : <><Face src={f.home.manager?.portrait ?? null} /><Face src={f.away.manager?.portrait ?? null} /></>}</span>
      <span>{key === 'clubs' ? 'Clubs' : 'Managers'}<small>{plural(f[key].meetings ?? f[key].count, 'meeting')}</small></span>
    </button>)}</div>}

    {!meetings ? <div className="fm-none"><p><strong>{kind === 'clubs' ? `${f.home.name} and ${f.away.name}` : `${managers[0]} and ${managers[1]}`} have not met</strong> in a top-five league match since 2012/13.</p></div> : <>
      <div className="fm-tally" role="group" aria-label={`${plural(meetings, 'meeting')}. Pick a result to see what 1u on it returned`}>{outcomes.map(i => {
        const o = record.outcomes[i], tone = o.roi === null || record.count < 3 ? 'short' : o.roi > 0 ? stale ? 'short' : 'up' : 'down';
        return <button type="button" key={i} data-side={i} aria-pressed={outcome === i} onClick={() => setOutcome(i)}>
          <OutcomeMark fixture={f} side={i} faces={kind === 'managers'} />
          <b>{results[i]}</b><span className="fm-tally-name">{i === 1 ? results[i] === 1 ? 'draw' : 'draws' : <>{names[i]} {results[i] === 1 ? 'win' : 'wins'}</>}</span>
          <span className="fm-roi" data-tone={tone}>{o.roi === null ? 'No odds' : <>{number(o.roi)}%<span className="sr-only"> past ROI</span></>}</span>
        </button>;
      })}</div>
      <span className="fm-split" aria-hidden="true">{outcomes.map(i => results[i] > 0 && <i key={i} data-side={i} style={{ flexGrow: results[i] }} />)}</span>
      {record.count > 0 && <p className="fm-verdict"><strong>1u on {outcome === 1 ? 'the draw' : names[outcome]} every time: <span data-tone={chosen.profit > 0 ? 'up' : 'down'}>{number(chosen.profit, 2)}u</span></strong> from {plural(record.count, 'meeting')} with odds. The odds expected {chosen.expectedWins.toFixed(1)} {outcome === 1 ? 'draws' : 'wins'} and there {chosen.wins === 1 ? 'was' : 'were'} {chosen.wins}.{chosen.withoutBest !== null && record.count > 2 && ` Without the best win: ${number(chosen.withoutBest, 2)}u.`}{record.count < 6 && <em> {record.count < 3 ? 'Too few to mean anything.' : 'Only a few meetings.'}</em>}</p>}
      {paired.length > 0 && <p className="fm-aligned">{paired.map(i => ['The home win', 'The draw', 'The away win'][i]).join(' and ').replace(/ and The/g, ' and the')} made a profit in the club record and in the manager record. {f.shared ? `${plural(f.shared, 'match').replace('matchs', 'matches')} counted in both.` : 'No match is in both.'}</p>}
      {kind === 'clubs' && form && !(covered && additional > 0) && <dl className="fm-goals">
        <div><dt>Goals a match</dt><dd><b>{form.goals.toFixed(1)}</b></dd></div>
        <div><dt>Over 2.5 goals</dt><dd><b>{form.over}<small> of {form.n}</small></b><Pips n={form.over} of={form.n} /></dd></div>
        <div><dt>Both teams scored</dt><dd><b>{form.both}<small> of {form.n}</small></b><Pips n={form.both} of={form.n} /></dd></div>
      </dl>}

      {failed && <p className="fm-note" role="alert">The match list could not load. <button type="button" onClick={() => setAttempt(attempt + 1)}>Try again</button></p>}
      {!rows && !failed && <p className="fm-note" role="status">Loading the meetings…</p>}
      {rows && rows.length > 0 && <>
        <ol className="fm-games" aria-label="Past meetings, latest first">{rows.slice(0, limit).map(r => {
          // From the recorded score: which of today's two sides won that day, wherever it was played.
          const won = r.score[0] === r.score[1] ? 1 : (r.score[0] > r.score[1]) === r.firstWasHome ? 0 : 2, profit = r.odds ? r.profits?.[outcome] ?? null : null;
          return <li key={r.id} data-side={won}>
            <span className="fm-game-date">{dateText(r.date)} {r.date.slice(0, 4)}{r.league !== f.league && <small>{leagues[r.league]}</small>}</span>
            <span className="fm-game"><span data-won={r.score[0] > r.score[1]}><span>{r.home}</span>{kind === 'clubs' && <Crest src={crests[r.home] ?? null} />}</span><b>{r.score[0]}<i>:</i>{r.score[1]}</b><span data-won={r.score[1] > r.score[0]}>{kind === 'clubs' && <Crest src={crests[r.away] ?? null} />}<span>{r.away}</span></span></span>
            <span className="fm-game-bet"><small className="sr-only">Odds on {names[outcome]} </small><span>{r.odds ? r.odds[outcome].toFixed(2) : 'No odds'}</span>{profit !== null && <b data-tone={profit > 0 ? 'up' : 'down'}>{number(profit, 2)}u</b>}</span>
          </li>;
        })}</ol>
        {rows.length > limit && <button type="button" className="fm-more" onClick={() => setLimit(limit + 20)}>Show {Math.min(20, rows.length - limit)} more</button>}
      </>}
    </>}
    {!covered && additional > 0 && kind === 'clubs' && <button type="button" className="fm-expand" onClick={onExpand}>Add {plural(additional, 'Championship meeting')}</button>}
    <p className="fm-fine">{wider ? 'Top-five leagues and Championship' : 'Top-five league matches'} since 2012/13. {kind === 'managers' ? 'Meetings follow the two managers from club to club.' : 'Both venues, whoever was in charge.'}{bases.length > 0 && ` Odds recorded before each match: ${bases.join(', ')}.`} Past returns do not predict the next one.</p>
    <div className="fm-links"><Link href={covered ? '/football-atlas?scope=covered' : '/football-atlas'} prefetch={false}><Icon name="club" />Club returns</Link><Link href="/manager-atlas" prefetch={false}><Icon name="manager" />Manager returns</Link></div>
  </>;
}

const per = (n: number, r: SeasonRecord) => r.p ? n / r.p : 0;
const points = (r: SeasonRecord) => per(3 * r.w + r.d, r);
export function SeasonTab({ fixture: f, home, away }: { fixture: FixtureCard; home?: TeamSeason; away?: TeamSeason }) {
  if (!home || !away) return <p className="fm-note">No league matches recorded for one of these clubs yet.</p>;
  const rows: [string, number, number][] = [
    ['Points a match', points(home.all), points(away.all)],
    ['Points: at home v on the road', points(home.home), points(away.away)],
    ['Goals scored a match', per(home.all.gf, home.all), per(away.all.gf, away.all)],
    ['Goals conceded a match', per(home.all.ga, home.all), per(away.all.ga, away.all)],
  ];
  return <>
    <div className="fm-season">{([[f.home, home, 0], [f.away, away, 2]] as const).map(([club, t, side]) => <section key={club.name} data-side={side} aria-label={`${club.name} this season`}>
      <h3><Crest src={club.crest} />{club.name}</h3>
      <dl>{([['w', 'won'], ['d', 'drawn'], ['l', 'lost']] as const).map(([k, word]) => <div key={k}><dd>{t.all[k]}</dd><dt>{word}</dt></div>)}</dl>
      <span className="fm-wdl" aria-hidden="true">{(['w', 'd', 'l'] as const).map(k => t.all[k] > 0 && <i key={k} data-result={k} style={{ flexGrow: t.all[k] }} />)}</span>
      <p><FormMarks results={t.last} /></p>
    </section>)}</div>
    <ul className="fm-duel">{rows.map(([label, a, b]) => {
      const most = Math.max(a, b, .01);
      return <li key={label}><b>{a.toFixed(1)}</b><span>{label}</span><b>{b.toFixed(1)}</b>
        <i aria-hidden="true"><i data-side="0" style={{ width: `${a / most * 100}%` }} /></i><i aria-hidden="true"><i data-side="2" style={{ width: `${b / most * 100}%` }} /></i></li>;
    })}</ul>
    <div className="fm-links">{[f.home, f.away].map(club => { const slug = researchClubSlug(f.league, club.name); return slug && <Link key={club.name} href={`/football-atlas/clubs/${slug}`} prefetch={false}><Crest src={club.crest} />{club.name}: all stats</Link>; })}</div>
  </>;
}

export function PlayersTab({ fixture: f, extras }: { fixture: FixtureCard; extras: MatchdayExtras }) {
  const lab = extras.lab[f.id];
  const person = (name: string, image: string | null, note: ReactNode, value?: string) => <li key={name}><Face src={image} /><span>{name}<small>{note}</small></span>{value && <b>{value}</b>}</li>;
  return <>
    <div className="fm-players">{[f.home, f.away].map((club, i) => {
      const penalty = extras.penalties[club.name], scorers = lab?.scorers[i] ?? [];
      return <section key={club.name} data-side={i * 2}>
        <h3><Crest src={club.crest} />{club.name}</h3>
        <h4>Penalties</h4>
        {penalty ? <ul>{person(penalty.first.name, penalty.first.image, 'Listed first')}{penalty.second && person(penalty.second.name, penalty.second.image, 'Listed second')}</ul> : <p className="fm-note">No order listed</p>}
        {penalty && <Link className="fm-text-link" href={penalty.href} prefetch={false}>{club.name} penalty takers</Link>}
        {scorers.length > 0 && <><h4>Likeliest scorers <small>our fair odds</small></h4><ul>{scorers.map(p => person(p.name, p.image, 'To score any time', p.fair.toFixed(2)))}</ul></>}
      </section>;
    })}</div>
    {lab ? <div className="fm-links"><Link href={lab.href} prefetch={false}><Icon name="players" />Line-ups and scorer odds</Link></div>
      : <p className="fm-fine">Line-ups and scorer odds join this tab when the Fair Odds Lab opens the match, usually two to three days before kick-off.</p>}
  </>;
}
