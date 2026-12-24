'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { researchClubSlug } from '@/lib/football-research-links';
import { Choices, cls, CopyLink, Curve, fmt, LeagueMark, LuckCell, OddsFilter, periodText, RecordBody, searchFromQuery, shareImage, signed, venueText, withSearch } from './ReturnsKit';
import FootballSeasonFilter from './FootballSeasonFilter';
import { priceBases, defaults, eligible, clubViewFromQuery, clubViewToQuery, hasPrices, leagueName, leagues, luckSummary, RANKING, secondLeagues, type Ranking as RankingView, type Sort, observations, summary, type Fixture, type Filters } from './football-core';
// Route-scoped presentation layer for the Atlas consistency pass. The live football-atlas.css is untouched.
import '@/app/football-atlas/football-atlas-consistency.css';
import { secondLeague, throughOf } from './second-leagues';
import styles from './ClubReturns.module.css';
const dateText = (day: string) => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${day}T12:00:00Z`));
type Archive = {
    fixtures: Fixture[];
    /** Clubs in a covered league this season. */
    current: Set<string>;
    teams: string[];
    crests: Record<string, string | null>;
    seasons: string[];
};
type Packed = {
    fixtures: [
        string,
        string,
        number,
        number,
        number,
        number,
        number,
        number,
        number | null,
        number | null,
        number | null,
        number
    ][];
    teams: string[];
    crests: Record<string, string | null>;
    seasons: string[];
    leagues: string[];
};
type Row = ReturnType<typeof summary> & ReturnType<typeof luckSummary> & { team: string };
function Crest({ team, crests }: {
    team: string;
    crests: Archive['crests'];
}) {
    const [failed, setFailed] = useState(false);
    return <span className="fa-crest">{crests[team] && !failed ?
            // Local, already optimised crest assets; avoid a runtime image transformation per historical club.
            // eslint-disable-next-line @next/next/no-img-element
            <img src={crests[team]!} alt="" width="36" height="36" loading="lazy" onError={() => setFailed(true)}/> : <svg viewBox="0 0 40 44" aria-hidden="true"><path d="M4 3h32v24c0 6-8 11-16 15C12 38 4 33 4 27Z" fill="#17382f" stroke="#57d196"/><text x="20" y="26" textAnchor="middle" fill="#fff" fontSize="14">{team.slice(0, 2).toUpperCase()}</text></svg>}</span>;
}
function TeamDetail({ team, data, filters, onChange, onClose }: {
    team: string;
    data: Archive;
    filters: Filters;
    onChange: (next: Filters) => void;
    onClose: () => void;
}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const [imageState, setImageState] = useState('Share image');
    const rows = observations(data.fixtures, team, filters);
    const slug = researchClubSlug([...data.fixtures].reverse().find(m => (m.home === team || m.away === team) && m.league in leagues)?.league ?? '', team);
    const base = eligible(data.fixtures, team, filters), priced = base.filter(hasPrices).length;
    useEffect(() => { const d = dialog.current!; d.showModal(); d.querySelector('h2')?.focus(); const old = document.body.style.overflow; document.body.style.overflow = 'hidden'; return () => { document.body.style.overflow = old; }; }, []);
    const save = () => { setImageState('Drawing…'); shareImage({ title: team, subject: 'club', path: 'football-atlas', filters, rows, league: leagueName(filters.league) }).then(() => setImageState('Image ready'), e => setImageState(e?.name === 'AbortError' ? 'Share image' : 'Could not make it')).finally(() => setTimeout(() => setImageState('Share image'), 2500)); };
    return <dialog aria-label={`${team} club record`} className="fa-dialog" ref={dialog} onCancel={onClose} onClick={e => { if (e.target === e.currentTarget)
        onClose(); }}><div className="fa-dialog-inner"><header className={`fa-detail-heading ${styles.recordHead}`}><div className="fa-club"><Crest team={team} crests={data.crests}/><div><h2 tabIndex={-1}>{team}</h2>{slug && <Link href={`/football-atlas/clubs/${slug}`} prefetch={false}>Form, xG and line-ups</Link>}</div></div><span className={styles.actions}><CopyLink /><button type="button" disabled={!rows.length} onClick={save}>{imageState}</button></span><button className="fa-close" onClick={onClose} aria-label="Close club record">Close ×</button></header>
 <Choices filters={filters} onChange={onChange}/><div className="fa-filters"><FootballSeasonFilter seasons={data.seasons} filters={filters} onChange={onChange}/><label>Venue<select aria-label="Venue" value={filters.venue} onChange={e => onChange({ ...filters, venue: e.target.value })}><option value="all">Home and away</option><option value="home">Home</option><option value="away">Away</option></select></label><OddsFilter filters={filters} onChange={onChange}/></div>
 <p className="fa-filter-note">{filters.league !== 'all' && `${leagueName(filters.league)} matches only. `}Favourite, underdog and odds describe {team}. {priced === base.length ? '' : `${base.length - priced} of ${base.length} matches have no usable odds and are left out.`}{filters.year !== 'all' ? ` Calendar year ${filters.year}.` : ''}</p>
 <RecordBody key={JSON.stringify(filters)} subject="club" rows={rows} filters={filters} update={onChange} rowsWith={next => observations(data.fixtures, team, next)} /></div></dialog>;
}

const minimums = [0, 30, 100, 250];
export default function FootballAtlasClient({ indexUrl }: { indexUrl: string }) {
    const [data, setData] = useState<Archive | null>(null), [error, setError] = useState(''), [attempt, setAttempt] = useState(0);
    const [second, setSecond] = useState<Record<string, Archive>>({}), [secondError, setSecondError] = useState('');
    const [view, setView] = useState<{ filters: Filters; ranking: RankingView; club: string | null }>({ filters: defaults, ranking: RANKING, club: null });
    const [ready, setReady] = useState(false), [search, setSearch] = useState(''), [limit, setLimit] = useState(30);
    const { filters, ranking, club } = view;
    const lower = filters.league in secondLeagues ? filters.league : null, loaded = lower ? lower in second : false;
    useEffect(() => { const timer = setTimeout(() => { setView(clubViewFromQuery(window.location.search)); setSearch(searchFromQuery(window.location.search)); setReady(true); }, 0); return () => clearTimeout(timer); }, []);
    // The address always describes what is on screen, so it can be shared or bookmarked.
    useEffect(() => { if (!ready) return; const query = withSearch(clubViewToQuery(view), search).toString(); window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`); }, [view, search, ready]);
    useEffect(() => {
        const controller = new AbortController();
        fetch(indexUrl, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then((p: Packed) => {
            const fixtures: Fixture[] = p.fixtures.map(r => ({ id: r[0], date: r[1], league: p.leagues[r[2]], season: p.seasons[r[3]], home: p.teams[r[4]], away: p.teams[r[5]], hg: r[6], ag: r[7], odds: r[8] === null ? null : [r[8], r[9]!, r[10]!], basis: priceBases[r[11]] ?? null }));
            setData(archive(fixtures, p.crests)); setError('');
        }).catch(() => { if (!controller.signal.aborted) setError('The archive could not be loaded. Please retry.'); });
        return () => controller.abort();
    }, [indexUrl, attempt]);
    // Each second division is a separate file, read only when someone asks for that league.
    useEffect(() => {
        if (!lower || loaded) return;
        const controller = new AbortController();
        secondLeague(lower, AbortSignal.any([controller.signal, AbortSignal.timeout(20000)])).then(({ fixtures, crests }) => { setSecond(old => ({ ...old, [lower]: archive(fixtures, crests) })); setSecondError(''); })
            .catch(() => { if (!controller.signal.aborted) setSecondError(lower); });
        return () => controller.abort();
    }, [lower, loaded, attempt]);
    // A club that has been in the top five keeps its badge from that archive.
    const shown = useMemo(() => !lower ? data : second[lower] ? { ...second[lower], crests: { ...data?.crests, ...second[lower].crests } } : null, [lower, second, data]);
    const rows = useMemo<Row[]>(() => !shown ? [] : shown.teams.filter(team => ranking.clubs === 'all' || shown.current.has(team)).map(team => { const found = observations(shown.fixtures, team, filters); return { team, ...summary(found), ...luckSummary(found) }; }).filter(r => r.bets >= Math.max(1, ranking.minimum)), [shown, filters, ranking.clubs, ranking.minimum]);
    const visible = useMemo(() => {
        const plain = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase(), term = plain(search.trim());
        const value = (r: Row) => ranking.sort === 'won' ? r.wonAbove : ranking.sort === 'profit' ? r.profit : ranking.sort === 'bets' ? r.bets : r.roi;
        return rows.filter(r => plain(r.team).includes(term)).sort((a, b) => (ranking.sort === 'name' ? b.team.localeCompare(a.team) : value(b) - value(a)) * (ranking.up ? -1 : 1) || b.bets - a.bets);
    }, [rows, search, ranking.sort, ranking.up]);
    const change = (next: Partial<Filters>) => { setView(v => ({ ...v, filters: { ...v.filters, ...next } })); setLimit(30); };
    const rank = (next: Partial<RankingView>) => { setView(v => ({ ...v, ranking: { ...v.ranking, ...next } })); setLimit(30); };
    const open = (team: string | null) => setView(v => ({ ...v, club: team }));
    const judged = rows.filter(r => r.luck), above = judged.filter(r => r.luck!.position === 'above').length, below = judged.filter(r => r.luck!.position === 'below').length;
    const chance = Math.max(1, Math.round(judged.length * .025));
    const heads: [Sort, string][] = [['name', 'Club'], ['roi', 'ROI'], ['won', 'Won vs expected'], ['profit', 'Profit'], ['bets', 'Bets']];
    const head = (key: Sort, label: string) => <button type="button" onClick={() => rank({ sort: key, up: ranking.sort === key ? !ranking.up : false })}>{label}{ranking.sort === key && <span aria-hidden="true">{ranking.up ? ' ↑' : ' ↓'}</span>}</button>;
    const sorted = (key: Sort): 'ascending' | 'descending' | undefined => ranking.sort !== key ? undefined : ranking.up ? 'ascending' : 'descending';
    const detail = club && shown?.teams.includes(club) ? shown : null;
    return <section className={styles.tool} aria-label="Club returns">
        <div className={styles.panel}>
            {([['League', { all: 'All five leagues', ...leagues }], ['Second divisions', secondLeagues]] as const).map(([label, list]) => <div className={styles.leagues} role="group" aria-label={label} key={label}>
                {list === secondLeagues && <span aria-hidden="true">Second divisions</span>}
                {Object.entries(list).map(([id, name]) => <button type="button" key={id} aria-pressed={filters.league === id} onClick={() => { change({ league: id }); open(null); }}><LeagueMark id={id} /><span>{name}</span></button>)}
            </div>)}
            <Choices filters={filters} onChange={change} />
            <details className={styles.filters}><summary><span>Filters</span><small>{periodText(filters)} · {venueText(filters)} · {ranking.minimum}+ bets{ranking.clubs === 'all' ? ' · every club' : ''}</small></summary>
                <div className="fa-filters">{shown && <FootballSeasonFilter seasons={shown.seasons} filters={filters} onChange={change} />}
                    <label>Venue<select value={filters.venue} onChange={e => change({ venue: e.target.value })}><option value="all">Home and away</option><option value="home">Home</option><option value="away">Away</option></select></label>
                    <OddsFilter filters={filters} onChange={change} />
                    <label>Fewest bets<select value={ranking.minimum} onChange={e => rank({ minimum: Number(e.target.value) })}>{minimums.map(n => <option key={n} value={n}>{n ? `${n}+` : 'Any'}</option>)}</select></label>
                    <label>Clubs<select value={ranking.clubs} onChange={e => rank({ clubs: e.target.value as RankingView['clubs'] })}><option value="current">This season’s clubs</option><option value="all">Every club since 2012</option></select></label></div>
                <p>Favourite, underdog and odds always describe the named club, whichever side you bet on. A draw loses a bet on either club.</p>
            </details>
        </div>
        {(lower ? secondError === lower : !!error) && <p className={styles.alert} role="alert">{lower ? `The ${secondLeagues[lower]} records could not be loaded.` : error} <button type="button" onClick={() => { setError(''); setSecondError(''); setAttempt(attempt + 1); }}>Try again</button></p>}
        {!shown ? <p className={styles.loading} role="status">Loading {lower ? secondLeagues[lower] : 'club'} records…</p> : <>
            <div className={styles.bar}>
                <label><span className="sr-only">Find a club</span><input type="search" placeholder="Find a club" value={search} onChange={e => { setSearch(e.target.value); setLimit(30); }} /></label>
                <p aria-live="polite"><strong>{visible.length}</strong> club{visible.length === 1 ? '' : 's'}{judged.length > 0 && !search && <> · {above} returned more than luck explains, {below} less. Chance alone would give about {chance} of each.</>}</p>
                <span className={styles.actions}><CopyLink /><button type="button" onClick={() => { setView({ filters: defaults, ranking: RANKING, club: null }); setSearch(''); setLimit(30); }}>Reset</button></span>
                <label className={styles.sort}>Sort<select value={ranking.sort} onChange={e => rank({ sort: e.target.value as Sort, up: false })}>{heads.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
            </div>
            <table className={styles.table}><caption className="sr-only">Club betting returns</caption>
                <thead><tr><th scope="col" aria-sort={sorted('name')}>{head('name', 'Club')}</th><th scope="col" aria-sort={sorted('roi')}>{head('roi', 'ROI')}</th><th scope="col">Luck range</th><th scope="col" aria-sort={sorted('won')}>{head('won', 'Won vs expected')}</th><th scope="col" aria-sort={sorted('profit')}>{head('profit', 'Profit')}</th><th scope="col" aria-sort={sorted('bets')}>{head('bets', 'Bets')}</th><th scope="col">Profit curve</th></tr></thead>
                <tbody>{visible.slice(0, limit).map((r, i) => <tr key={r.team} onClick={e => { if (!(e.target as HTMLElement).closest('button')) open(r.team); }}>
                    <th scope="row"><span className={styles.rank}>{i + 1}</span><Crest team={r.team} crests={shown.crests} /><button type="button" onClick={() => open(r.team)}>{r.team}<span className="sr-only">: open the full record</span></button></th>
                    <td className={styles.roi} data-up={r.roi >= 0}>{signed(r.roi)}%</td>
                    <td className={styles.luck}><LuckCell luck={r.luck} roi={r.roi} /></td>
                    <td data-label="Vs odds">{signed(r.wonAbove)}<small>{r.wins} won, {r.expected.toFixed(0)} expected</small></td>
                    <td data-label="Profit" className={cls(r.profit)}>{signed(r.profit)}u</td>
                    <td data-label="Bets">{fmt(r.bets)}</td>
                    <td className={styles.trend}><Curve curve={r.curve} up={r.profit >= 0} /></td>
                </tr>)}</tbody></table>
            {!visible.length && <p className={styles.loading}>No clubs match. Try fewer bets or more seasons.</p>}
            {visible.length > limit && <button type="button" className={styles.more} onClick={() => setLimit(limit + 40)}>Show {Math.min(40, visible.length - limit)} more clubs</button>}
            <p className={styles.note}>1u on {filters.side === 'team' ? 'the club to win' : filters.side === 'draw' ? 'the draw' : 'its opponent to win'} in every league match with recorded odds{filters.role === 'all' ? '' : ` when the club was the ${filters.role}`}. The luck range is where 95 in 100 such records would finish if every price was fair.{lower && ` ${secondLeagues[lower]} regular season since 2012/13, through ${dateText(throughOf(lower))}.`} Clubs share matches, so do not add their profits together. Past results, not a forecast.</p>
        </>}
        {detail && <TeamDetail key={club} team={club!} data={detail} filters={filters} onChange={change} onClose={() => open(null)} />}
    </section>;
}
function archive(fixtures: Fixture[], crests: Archive['crests']): Archive {
    fixtures.sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
    const seasons = [...new Set(fixtures.map(f => f.season))].sort();
    return { fixtures, crests, seasons, teams: [...new Set(fixtures.flatMap(f => [f.home, f.away]))].sort(), current: new Set(fixtures.filter(f => f.season === seasons.at(-1)).flatMap(f => [f.home, f.away])) };
}
