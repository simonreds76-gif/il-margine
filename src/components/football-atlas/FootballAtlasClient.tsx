'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { drawShareCard } from '@/components/return-atlas/share-card.mjs';
import LuckBar from '@/components/LuckBar';
import { researchClubSlug } from '@/lib/football-research-links';
import extension from '@/data/covered-leagues-release.json';
import baseRelease from '@/data/football-atlas-release.json';
import Chart from './FootballProfitChart';
import FootballSeasonFilter from './FootballSeasonFilter';
import { priceBasisLabel, priceBases, bands, defaults, eligible, clubViewFromQuery, clubViewToQuery, hasPrices, leagues, luckSummary, RANKING, type Ranking as RankingView, type Sort, observations, summary, type Luck, type Fixture, type Observation, type Filters, type Side } from './football-core';
// Route-scoped presentation layer for the Atlas consistency pass. The live football-atlas.css is untouched.
import '@/app/football-atlas/football-atlas-consistency.css';
import styles from './ClubReturns.module.css';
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
const signed = (n: number, d = 1) => (n > 0 ? '+' : '') + n.toFixed(d);
const cls = (n: number) => n < 0 ? 'fa-negative' : 'fa-positive';
const fmt = (n: number) => n.toLocaleString('en-GB');
const priceText = (n: number) => n.toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 6 });
const shortSeason = (s: string) => s.slice(0, 4) + '/' + s.slice(-2);
const sideLabel: Record<Side, string> = { team: 'Back the club', draw: 'Back the draw', opponent: 'Back its opponent' };
const verdict: Record<Luck['position'], string> = { above: 'Above luck', inside: 'Within luck', below: 'Below luck' };
function LeagueMark({ id }: { id: string }) {
    if (id === 'all' || id === 'championship') return <span className={styles.leagueText} aria-hidden="true">{id === 'all' ? 'All' : 'EFL'}</span>;
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={`/league-logos/${id === 'premier-league' ? 'epl' : id}.png`} alt="" width="28" height="28" />;
}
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
function Segments<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (next: T) => void }) {
    return <div className={styles.segment}><span>{label}</span><div role="group" aria-label={label}>{options.map(([id, text]) => <button type="button" key={id} aria-pressed={value === id} onClick={() => onChange(id)}>{text}</button>)}</div></div>;
}
const periodText = (f: Filters) => f.year !== 'all' ? f.year : f.season === 'all' ? 'Since 2012/13' : f.season.startsWith('latest:') ? `Latest ${f.season.slice(7)} seasons` : f.season.startsWith('range:') ? f.season.split(':').slice(1).map(shortSeason).join(' to ') : shortSeason(f.season);
const venueText = (f: Filters) => f.venue === 'all' ? 'home and away' : `${f.venue} only`;
/** The picture people post: one club's record, its size and whether luck explains it. */
async function shareImage(team: string, filters: Filters, rows: Observation[], league: string) {
    const stats = summary(rows), { wonAbove, luck } = luckSummary(rows);
    const logo = await new Promise<HTMLImageElement | null>(done => { const image = new Image(); image.onload = () => done(image); image.onerror = () => done(null); image.src = '/logo.png'; });
    const odds = filters.min === 1 && filters.max === Infinity ? '' : ` · club odds ${filters.min === 1 ? 'up to' : filters.min}${filters.max === Infinity ? '+' : ` ${filters.min === 1 ? '' : 'to '}${filters.max}`}`;
    const content = { title: team, scope: league.toUpperCase(), link: 'ilmargine.bet/football-atlas', bet: `${{ team: 'Betting on the club', draw: 'Betting on the draw', opponent: 'Betting on its opponent' }[filters.side]}${filters.role === 'all' ? '' : ` when the club was the ${filters.role}`}`, view: `${periodText(filters)} · ${venueText(filters)}${odds}`,
        roi: `${signed(stats.roi)}%`, tone: stats.roi >= 0 ? 'positive' : 'negative', stats: [['Bets', String(stats.bets)], ['Won and lost', `${stats.wins}–${stats.losses}`], ['Profit', `${signed(stats.profit)}u`], ['Won vs expected', signed(wonAbove)]],
        verdict: luck ? `${luck.position === 'inside' ? 'Inside' : luck.position === 'above' ? 'Above' : 'Below'} the luck range` : 'Too few bets to judge', footer: '1u per match at recorded odds. Past results, not a forecast. 18+' };
    const canvas = drawShareCard(document.createElement('canvas'), content, rows.map(r => ({ fair: r.fair, odds: r.price, profit: r.profit })), { logo, family: getComputedStyle(document.body).fontFamily } as object) as HTMLCanvasElement;
    const blob = await new Promise<Blob | null>(done => canvas.toBlob(done, 'image/png'));
    if (!blob) throw Error('No image');
    const file = new File([blob], `club-returns-${team.normalize('NFKD').replace(/[^A-Za-z0-9]+/g, '-').toLowerCase()}.png`, { type: 'image/png' });
    // Phones open their own share sheet; elsewhere the picture is saved to attach by hand.
    if (window.matchMedia('(pointer: coarse)').matches && navigator.canShare?.({ files: [file] })) { await navigator.share({ files: [file], text: `${team}: ${signed(stats.roi)}% ROI over ${stats.bets} bets`, url: window.location.href }); return; }
    const link = document.createElement('a'); link.href = URL.createObjectURL(file); link.download = file.name; link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
function CopyLink() {
    const [copied, setCopied] = useState(false);
    return <button type="button" onClick={() => { void navigator.clipboard?.writeText(window.location.href).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); }}>{copied ? 'Link copied' : 'Copy link'}</button>;
}
const sides = [['team', 'The club'], ['draw', 'The draw'], ['opponent', 'Its opponent']] as const;
const roles = [['all', 'Every match'], ['favourite', 'Favourite'], ['underdog', 'Underdog']] as const;
function Choices({ filters, onChange }: { filters: Filters; onChange: (next: Filters) => void }) {
    return <div className={styles.question}>
        <Segments label="Bet on" value={filters.side} options={sides} onChange={side => onChange({ ...filters, side })} />
        <Segments label="When the club was" value={filters.role} options={roles} onChange={role => onChange({ ...filters, role })} />
    </div>;
}
function Curve({ curve, up }: { curve: number[]; up: boolean }) {
    const every = Math.max(1, Math.floor(curve.length / 60)), points = curve.filter((_, i) => i % every === 0 || i === curve.length - 1);
    const low = Math.min(...points), range = Math.max(...points) - low || 1;
    return <svg className={styles.curve} data-up={up} viewBox="0 0 112 32" width="112" height="32" aria-hidden="true"><polyline points={points.map((v, i) => `${(112 * i / Math.max(1, points.length - 1)).toFixed(1)},${(30 - 28 * (v - low) / range).toFixed(1)}`).join(' ')} /></svg>;
}
function LuckCell({ luck, roi }: { luck: Luck | null; roi: number }) {
    return luck ? <><LuckBar low={luck.low} high={luck.high} roi={roi} /><small data-luck={luck.position}>{verdict[luck.position]}</small></> : <small>Under 30 bets</small>;
}
function OddsFilter({ filters, onChange }: {
    filters: Filters;
    onChange: (next: Filters) => void;
}) {
    const root = useRef<HTMLDetailsElement>(null);
    const [min, setMin] = useState(''), [max, setMax] = useState(''), [error, setError] = useState('');
    const preset = bands.find(b => b.min === filters.min && b.max === filters.max && filters.upperExclusive);
    const label = preset?.label ?? (filters.min === 1 && filters.max === Infinity ? 'Any odds' : `${filters.min === 1 ? 'Any' : filters.min} – ${filters.max === Infinity ? 'Any' : filters.max}`);
    return <details className="fa-odds" ref={root}><summary><span>Club odds</span><strong>{label}</strong><span aria-hidden="true">⌄</span></summary><div className="fa-odds-pop"><p>Filter by the named team’s win price, whichever bet you select.</p><div className="fa-band-grid"><button aria-pressed={filters.min === 1 && filters.max === Infinity && !filters.upperExclusive} onClick={() => { onChange({ ...filters, min: 1, max: Infinity, upperExclusive: false }); root.current!.open = false; }}>Any odds</button>{bands.map(b => <button key={b.min} aria-pressed={preset === b} onClick={() => { onChange({ ...filters, min: b.min, max: b.max, upperExclusive: true }); root.current!.open = false; }}>{b.label}</button>)}</div><form onSubmit={e => { e.preventDefault(); const lo = min === '' ? 1 : Number(min), hi = max === '' ? Infinity : Number(max); if (!Number.isFinite(lo) || lo < 1 || (min !== '' && lo <= 1) || Number.isNaN(hi) || (max !== '' && !Number.isFinite(hi)) || hi <= 1 || hi < lo) {
        setError('Enter decimal odds above 1.00, with maximum at least the minimum.');
        return;
    } setError(''); onChange({ ...filters, min: lo, max: hi, upperExclusive: false }); root.current!.open = false; }}><label>From<input value={min} onChange={e => setMin(e.target.value)} type="number" min="1.01" step="any" placeholder="Any"/></label><label>To<input value={max} onChange={e => setMax(e.target.value)} type="number" min="1.01" step="any" placeholder="Any"/></label><button>Apply</button></form>{error && <p role="alert">{error}</p>}<small>Preset upper limits belong to the next band. Custom limits are inclusive.</small></div></details>;
}
function TeamDetail({ team, data, filters, onChange, onClose }: {
    team: string;
    data: Archive;
    filters: Filters;
    onChange: (next: Filters) => void;
    onClose: () => void;
}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const [limit, setLimit] = useState(25), [imageState, setImageState] = useState('Share image');
    const rows = observations(data.fixtures, team, filters), stats = summary(rows), luck = luckSummary(rows);
    const slug = researchClubSlug([...data.fixtures].reverse().find(m => (m.home === team || m.away === team) && m.league !== 'championship')?.league ?? '', team);
    const base = eligible(data.fixtures, team, filters), priced = base.filter(hasPrices).length;
    useEffect(() => { const d = dialog.current!; d.showModal(); d.querySelector('h2')?.focus(); const old = document.body.style.overflow; document.body.style.overflow = 'hidden'; return () => { document.body.style.overflow = old; }; }, []);
    const update = (f: Filters) => { onChange(f); setLimit(25); };
    const save = () => { setImageState('Drawing…'); shareImage(team, filters, rows, leagues[filters.league as keyof typeof leagues] ?? (filters.league === 'championship' ? 'Championship' : 'Five leagues')).then(() => setImageState('Image ready'), e => setImageState(e?.name === 'AbortError' ? 'Share image' : 'Could not make it')).finally(() => setTimeout(() => setImageState('Share image'), 2500)); };
    return <dialog aria-label={`${team} club record`} className="fa-dialog" ref={dialog} onCancel={onClose} onClick={e => { if (e.target === e.currentTarget)
        onClose(); }}><div className="fa-dialog-inner"><header className={`fa-detail-heading ${styles.recordHead}`}><div className="fa-club"><Crest team={team} crests={data.crests}/><div><h2 tabIndex={-1}>{team}</h2>{slug && <Link href={`/football-atlas/clubs/${slug}`} prefetch={false}>Form, xG and line-ups</Link>}</div></div><span className={styles.actions}><CopyLink /><button type="button" disabled={!rows.length} onClick={save}>{imageState}</button></span><button className="fa-close" onClick={onClose} aria-label="Close club record">Close ×</button></header>
 <Choices filters={filters} onChange={update}/><div className="fa-filters"><FootballSeasonFilter seasons={data.seasons} filters={filters} onChange={update}/><label>Venue<select aria-label="Venue" value={filters.venue} onChange={e => update({ ...filters, venue: e.target.value })}><option value="all">Home and away</option><option value="home">Home</option><option value="away">Away</option></select></label><OddsFilter filters={filters} onChange={update}/></div>
 <p className="fa-filter-note">Favourite, underdog and odds describe {team}. {priced === base.length ? '' : `${base.length - priced} of ${base.length} matches have no usable odds and are left out.`}{filters.year !== 'all' ? ` Calendar year ${filters.year}.` : ''}</p>
 <div className={styles.stats}>
  <div><span>ROI</span><strong className={cls(stats.roi)}>{stats.bets ? `${signed(stats.roi)}%` : '—'}</strong><LuckCell luck={luck.luck} roi={stats.roi}/></div>
  <div><span>Profit at 1u a match</span><strong className={cls(stats.profit)}>{signed(stats.profit)}u</strong><small>Largest fall {stats.drawdown.toFixed(1)}u</small></div>
  <div><span>Won vs expected</span><strong className={cls(luck.wonAbove)}>{signed(luck.wonAbove)}</strong><small>{stats.wins} won, {luck.expected.toFixed(1)} expected by the odds</small></div>
  <div><span>Bets</span><strong>{fmt(stats.bets)}</strong><small>Results: {stats.results.W}W {stats.results.D}D {stats.results.L}L</small></div>
 </div>
 {luck.luck && <p className={styles.answer}>{{ team: 'Backing the club', draw: 'Backing the draw', opponent: 'Backing its opponent' }[filters.side]} in these {fmt(stats.bets)} matches returned {signed(stats.roi)}%. Luck alone would give anything from {signed(luck.luck.low)}% to {signed(luck.luck.high)}%, {luck.luck.position === 'inside' ? 'so luck could explain it' : `so this is ${luck.luck.position} what luck usually explains. It is still a past record, not a forecast`}.</p>}
 <Chart rows={rows}/><div className={`fa-breakdowns ${styles.breakdowns}`}><section><h3>By season</h3><div className="fa-table-wrap"><table><thead><tr><th>Season</th><th>Bets</th><th>Profit</th><th>ROI</th></tr></thead><tbody>{[...new Set(rows.map(r => r.season))].reverse().map(s => { const a = summary(rows.filter(r => r.season === s)); return <tr key={s}><td><button onClick={() => update({ ...filters, season: s })}>{shortSeason(s)}</button></td><td>{a.bets}</td><td className={cls(a.profit)}>{signed(a.profit)}u</td><td className={cls(a.roi)}>{signed(a.roi)}%</td></tr>; })}</tbody></table></div></section><section><h3>By club odds</h3><div className="fa-table-wrap"><table><thead><tr><th>Odds</th><th>Bets</th><th>Profit</th><th>ROI</th></tr></thead><tbody>{bands.map(b => { const a = summary(observations(data.fixtures, team, { ...filters, min: b.min, max: b.max, upperExclusive: true })); return <tr key={b.min}><td><button onClick={() => update({ ...filters, min: b.min, max: b.max, upperExclusive: true })}>{b.label}</button></td><td>{a.bets}</td><td className={cls(a.profit)}>{a.bets ? `${signed(a.profit)}u` : '—'}</td><td className={cls(a.roi)}>{a.bets ? `${signed(a.roi)}%` : '—'}</td></tr>; })}</tbody></table></div></section></div>
 <section className="fa-ledger"><h3>Every bet</h3><p className="fa-filter-note">90-minute results. {sideLabel[filters.side]}, 1u each. Largest winning bet: {signed(stats.largestWin)}u.</p><div className="fa-table-wrap"><table className="fa-match-table"><thead><tr><th>Date / fixture</th><th>Team role</th><th>Team odds</th><th>Selection backed</th><th>Price</th><th>Profit</th></tr></thead><tbody>{rows.slice().reverse().slice(0, limit).map(r => <tr key={r.id}><td className="fa-match-fixture"><small>{r.date} · {shortSeason(r.season)}</small><strong>{r.home} {r.hg}–{r.ag} {r.away}</strong></td><td className="fa-match-role"><span className="fa-cell-label">Team role</span><span className="fa-role-badge">{r.role === 'level' ? 'Equal prices' : r.role}</span></td><td className="fa-match-team-price"><span className="fa-cell-label">Team odds</span>{priceText(r.teamOdds)}</td><td className="fa-match-selection"><span className="fa-cell-label">Selection backed</span>{filters.side === 'draw' ? 'Draw' : filters.side === 'opponent' ? r.opponent : team}</td><td className="fa-match-price"><span className="fa-cell-label">Backed price</span>{priceText(r.price)}<small>{priceBasisLabel(r.basis)}</small></td><td className={`fa-match-profit ${cls(r.profit)}`}><span className="fa-cell-label">Net profit</span>{signed(r.profit, 2)}u<small>{r.won ? 'Won' : 'Lost'}</small></td></tr>)}</tbody></table></div>{rows.length > limit && <button className="fa-more" onClick={() => setLimit(limit + 25)}>Show 25 more matches ({rows.length - limit} remaining)</button>}</section>
 <p className="fa-filter-note">Past results, not a forecast. Clubs share matches, so do not add two records together.</p></div></dialog>;
}

const minimums = [0, 30, 100, 250];
export default function FootballAtlasClient({ indexUrl }: { indexUrl: string }) {
    const [data, setData] = useState<Archive | null>(null), [error, setError] = useState(''), [attempt, setAttempt] = useState(0);
    const [lower, setLower] = useState<Archive | null>(null), [lowerError, setLowerError] = useState(false);
    const [view, setView] = useState<{ filters: Filters; ranking: RankingView; club: string | null }>({ filters: defaults, ranking: RANKING, club: null });
    const [ready, setReady] = useState(false), [search, setSearch] = useState(''), [limit, setLimit] = useState(30);
    const { filters, ranking, club } = view;
    const championship = filters.league === 'championship', available = extension.footballVersion === baseRelease.version;
    useEffect(() => { const timer = setTimeout(() => { setView(clubViewFromQuery(window.location.search)); setReady(true); }, 0); return () => clearTimeout(timer); }, []);
    // The address always describes what is on screen, so it can be shared or bookmarked.
    useEffect(() => { if (!ready) return; const query = clubViewToQuery(view).toString(); window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`); }, [view, ready]);
    useEffect(() => {
        const controller = new AbortController();
        fetch(indexUrl, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then((p: Packed) => {
            const fixtures: Fixture[] = p.fixtures.map(r => ({ id: r[0], date: r[1], league: p.leagues[r[2]], season: p.seasons[r[3]], home: p.teams[r[4]], away: p.teams[r[5]], hg: r[6], ag: r[7], odds: r[8] === null ? null : [r[8], r[9]!, r[10]!], basis: priceBases[r[11]] ?? null }));
            setData(archive(fixtures, p.crests)); setError('');
        }).catch(() => { if (!controller.signal.aborted) setError('The archive could not be loaded. Please retry.'); });
        return () => controller.abort();
    }, [indexUrl, attempt]);
    // Championship history is a separate file, read only when someone asks for that league.
    useEffect(() => {
        if (!championship || lower || !available) return;
        const controller = new AbortController();
        fetch(extension.historyUrl, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then((extra: { columns: string[]; rows: unknown[][]; crests?: Record<string, string> }) => {
            const fixtures = extra.rows.map(row => Object.fromEntries(extra.columns.map((key, i) => [key, row[i]])) as Fixture);
            setLower(archive(fixtures, extra.crests ?? {})); setLowerError(false);
        }).catch(() => { if (!controller.signal.aborted) setLowerError(true); });
        return () => controller.abort();
    }, [championship, lower, available, attempt]);
    const shown = championship ? lower : data;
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
            <div className={styles.leagues} role="group" aria-label="League">{[['all', 'All five leagues'], ...Object.entries(leagues), ['championship', 'Championship']].map(([id, name]) => <button type="button" key={id} aria-pressed={filters.league === id} disabled={id === 'championship' && !available} onClick={() => { change({ league: id }); open(null); }}><LeagueMark id={id} /><span>{name}</span></button>)}</div>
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
        {(championship ? lowerError : !!error) && <p className={styles.alert} role="alert">{championship ? 'The Championship archive could not be loaded.' : error} <button type="button" onClick={() => { setError(''); setLowerError(false); setAttempt(attempt + 1); }}>Try again</button></p>}
        {!shown ? <p className={styles.loading} role="status">Loading {championship ? 'Championship' : 'club'} records…</p> : <>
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
            <p className={styles.note}>1u on {filters.side === 'team' ? 'the club to win' : filters.side === 'draw' ? 'the draw' : 'its opponent to win'} in every league match with recorded odds{filters.role === 'all' ? '' : ` when the club was the ${filters.role}`}. The luck range is where 95 in 100 such records would finish if every price was fair.{championship && ` Championship regular season, through ${extension.through}.`} Clubs share matches, so do not add their profits together. Past results, not a forecast.</p>
        </>}
        {detail && <TeamDetail key={club} team={club!} data={detail} filters={filters} onChange={change} onClose={() => open(null)} />}
    </section>;
}
function archive(fixtures: Fixture[], crests: Archive['crests']): Archive {
    fixtures.sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
    const seasons = [...new Set(fixtures.map(f => f.season))].sort();
    return { fixtures, crests, seasons, teams: [...new Set(fixtures.flatMap(f => [f.home, f.away]))].sort(), current: new Set(fixtures.filter(f => f.season === seasons.at(-1)).flatMap(f => [f.home, f.away])) };
}
