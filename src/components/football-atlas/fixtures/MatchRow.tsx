'use client';

import Image from 'next/image';
import { useState, type CSSProperties } from 'react';
import { ChanceBar, FormMarks, OddsBoxes, OddsPending } from '@/components/match-odds/MatchOdds';
import { matchColours } from '@/lib/club-colours';
import type { MatchOdds } from '@/lib/match-odds';
import { Crest, dateText, Face, Icon, leagueLogo, leagues, longDate, plural, timeText } from './board-text';
import type { MatchdayExtras } from './extras';
import { bothPositiveOutcomes } from './history-filter';
import { MeetingsTab, OddsTab, PlayersTab, SeasonTab } from './MatchTabs';
import type { Club, EvidencePayload, FixtureCard } from './types';

type Tab = 'odds' | 'meetings' | 'season' | 'players';

/** A club in the list. Once the match is open the same block becomes half of the poster. */
function Side({ club, side, open, last }: { club: Club; side: 'Home' | 'Away'; open: boolean; last?: string }) {
  return <span className="fm-side">
    {open && club.crest ? <Image className="fm-bigcrest" src={club.crest} alt="" width={84} height={84} unoptimized /> : <Crest src={club.crest} />}
    <strong><span className="sr-only">{side}: </span>{club.name}</strong>
    {open && last && <FormMarks results={last} />}
    {open && club.manager && <span className="fm-coach"><Face src={club.manager.portrait} /><span><span className="sr-only">Manager: </span>{club.manager.name}</span></span>}
  </span>;
}

export default function MatchRow({ fixture: f, extras, odds, oddsReady, stale, load, focused, initialKind, covered, additional, onExpand, showDate }: { fixture: FixtureCard; extras: MatchdayExtras; odds: MatchOdds | null; oddsReady: boolean; stale: boolean; load: () => Promise<EvidencePayload>; focused: boolean; initialKind?: 'managers' | 'clubs'; covered: boolean; additional: number; onExpand: () => void; showDate: boolean }) {
  const [open, setOpen] = useState(focused);
  const [picked, setTab] = useState<Tab | null>(initialKind ? 'meetings' : null);
  const tab: Tab = picked === 'odds' && !odds ? 'meetings' : picked ?? (odds ? 'odds' : 'meetings');
  const names: [string, string] = [f.home.name, f.away.name], [a, b] = matchColours(...names);
  const form = extras.form[f.id], results = f.clubs.results, meetings = f.clubs.meetings ?? f.clubs.count, season = extras.season.teams;
  const tabs: [Tab, string][] = [...(odds ? [['odds', 'Odds'] as [Tab, string]] : []), ['meetings', 'Meetings'], ['season', 'Season'], ['players', 'Players']];
  return <article className="fm-row" style={{ scrollMarginTop: 100, '--a': a, '--b': b } as CSSProperties} id={f.id} aria-label={`${f.home.name} versus ${f.away.name}`}>
    <details open={open} onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>
        <span className="fm-rowgrid">
          <span className="fm-when">
            {open && <span className="fm-date">{longDate(f.kickoff)}</span>}
            <time dateTime={f.kickoff}>{timeText(f.kickoff)}</time>
            {showDate && !open && <span className="fm-date">{dateText(f.kickoff)}</span>}
            <span className="fm-comp" title={`${leagues[f.league]} · Round ${f.round}`}><Image src={leagueLogo(f.league)} alt="" width={16} height={16} unoptimized /><span aria-hidden="true">{open ? 'Round ' : 'R'}{f.round}</span><span className="sr-only">{leagues[f.league]}, round {f.round}. </span></span>
          </span>
          <span className="fm-sides"><Side club={f.home} side="Home" open={open} last={season[f.home.name]?.last} /><Side club={f.away} side="Away" open={open} last={season[f.away.name]?.last} /></span>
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
        <div className="fm-tabs" role="group" aria-label={`${f.home.name} v ${f.away.name}`}>{tabs.map(([key, label]) => <button type="button" key={key} aria-pressed={tab === key} onClick={() => setTab(key)}><Icon name={key} />{label}</button>)}</div>
        <div className="fm-tab">
          {tab === 'odds' && odds && <OddsTab fixture={f} odds={odds} />}
          {tab === 'meetings' && <MeetingsTab fixture={f} form={form} stale={stale} paired={bothPositiveOutcomes(f, stale)} covered={covered} additional={additional} load={load} onExpand={onExpand} initialKind={initialKind} />}
          {tab === 'season' && <SeasonTab fixture={f} home={season[f.home.name]} away={season[f.away.name]} />}
          {tab === 'players' && <PlayersTab fixture={f} extras={extras} />}
        </div>
      </div>}
    </details>
  </article>;
}
