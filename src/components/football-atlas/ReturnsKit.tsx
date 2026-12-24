'use client';
// The pieces the club and manager returns pages share, so both read the same way.
import { useRef, useState, type ReactNode } from 'react';
import LuckBar from '@/components/LuckBar';
import { drawShareCard } from '@/components/return-atlas/share-card.mjs';
import Chart from './FootballProfitChart';
import { bands, luckSummary, priceBasisLabel, summary, type Filters, type Luck, type Observation, type Side } from './football-core';
import styles from './ClubReturns.module.css';

/** What the record is about: a club, or the team a manager was in charge of. */
export type Subject = 'club' | 'team';
export const signed = (n: number, d = 1) => (n > 0 ? '+' : '') + n.toFixed(d);
export const cls = (n: number) => n < 0 ? 'fa-negative' : 'fa-positive';
export const fmt = (n: number) => n.toLocaleString('en-GB');
const priceText = (n: number) => n.toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 6 });
export const shortSeason = (s: string) => s.slice(0, 4) + '/' + s.slice(-2);
const backing: Record<Subject, Record<Side, string>> = { club: { team: 'Backing the club', draw: 'Backing the draw', opponent: 'Backing its opponent' }, team: { team: 'Backing his team', draw: 'Backing the draw', opponent: 'Backing the other team' } };
const verdict: Record<Luck['position'], string> = { above: 'Above luck', inside: 'Within luck', below: 'Below luck' };
export function LeagueMark({ id }: { id: string }) {
    if (id === 'all' || id === 'championship') return <span className={styles.leagueText} aria-hidden="true">{id === 'all' ? 'All' : 'EFL'}</span>;
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={`/league-logos/${id === 'premier-league' ? 'epl' : id}.png`} alt="" width="28" height="28" />;
}
export function Segments<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (next: T) => void }) {
    return <div className={styles.segment}><span>{label}</span><div role="group" aria-label={label}>{options.map(([id, text]) => <button type="button" key={id} aria-pressed={value === id} onClick={() => onChange(id)}>{text}</button>)}</div></div>;
}
export const periodText = (f: Filters) => f.year !== 'all' ? f.year : f.season === 'all' ? 'Since 2012/13' : f.season.startsWith('latest:') ? `Latest ${f.season.slice(7)} seasons` : f.season.startsWith('range:') ? f.season.split(':').slice(1).map(shortSeason).join(' to ') : shortSeason(f.season);
export const venueText = (f: Filters) => f.venue === 'all' ? 'home and away' : `${f.venue} only`;
/** The picture people post: one record, its size and whether luck explains it. */
export async function shareImage({ title, subject, path, filters, rows, league }: { title: string; subject: Subject; path: string; filters: Filters; rows: Observation[]; league: string }) {
    const stats = summary(rows), { wonAbove, luck } = luckSummary(rows);
    const logo = await new Promise<HTMLImageElement | null>(done => { const image = new Image(); image.onload = () => done(image); image.onerror = () => done(null); image.src = '/logo.png'; });
    const odds = filters.min === 1 && filters.max === Infinity ? '' : ` · ${subject} odds ${filters.min === 1 ? 'up to' : filters.min}${filters.max === Infinity ? '+' : ` ${filters.min === 1 ? '' : 'to '}${filters.max}`}`;
    const content = { title, scope: league.toUpperCase(), link: `ilmargine.bet/${path}`, bet: `${{ team: subject === 'club' ? 'Betting on the club' : 'Betting on his team', draw: 'Betting on the draw', opponent: subject === 'club' ? 'Betting on its opponent' : 'Betting on the other team' }[filters.side]}${filters.role === 'all' ? '' : ` when the ${subject} was the ${filters.role}`}`, view: `${periodText(filters)} · ${venueText(filters)}${odds}`,
        roi: `${signed(stats.roi)}%`, tone: stats.roi >= 0 ? 'positive' : 'negative', stats: [['Bets', String(stats.bets)], ['Won and lost', `${stats.wins}–${stats.losses}`], ['Profit', `${signed(stats.profit)}u`], ['Won vs expected', signed(wonAbove)]],
        verdict: luck ? `${luck.position === 'inside' ? 'Inside' : luck.position === 'above' ? 'Above' : 'Below'} the luck range` : 'Too few bets to judge', footer: '1u per match at recorded odds. Past results, not a forecast. 18+' };
    const canvas = drawShareCard(document.createElement('canvas'), content, rows.map(r => ({ fair: r.fair, odds: r.price, profit: r.profit })), { logo, family: getComputedStyle(document.body).fontFamily } as object) as HTMLCanvasElement;
    const blob = await new Promise<Blob | null>(done => canvas.toBlob(done, 'image/png'));
    if (!blob) throw Error('No image');
    const file = new File([blob], `${path}-${title.normalize('NFKD').replace(/[^A-Za-z0-9]+/g, '-').toLowerCase()}.png`, { type: 'image/png' });
    // Phones open their own share sheet; elsewhere the picture is saved to attach by hand.
    if (window.matchMedia('(pointer: coarse)').matches && navigator.canShare?.({ files: [file] })) { await navigator.share({ files: [file], text: `${title}: ${signed(stats.roi)}% ROI over ${stats.bets} bets`, url: window.location.href }); return; }
    const link = document.createElement('a'); link.href = URL.createObjectURL(file); link.download = file.name; link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
/** The name typed in the search box travels with the link too. */
export function withSearch(query: URLSearchParams, search: string) { if (search.trim()) query.set('find', search.trim().slice(0, 60)); return query; }
export const searchFromQuery = (search: string) => (new URLSearchParams(search).get('find') ?? '').slice(0, 60);
export function CopyLink() {
    const [copied, setCopied] = useState(false);
    return <button type="button" onClick={() => { void navigator.clipboard?.writeText(window.location.href).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); }}>{copied ? 'Link copied' : 'Copy link'}</button>;
}
const sides = { club: [['team', 'The club'], ['draw', 'The draw'], ['opponent', 'Its opponent']], team: [['team', 'His team'], ['draw', 'The draw'], ['opponent', 'The other team']] } as const;
const roles = [['all', 'Every match'], ['favourite', 'Favourite'], ['underdog', 'Underdog']] as const;
export function Choices({ filters, onChange, subject = 'club' }: { subject?: Subject; filters: Filters; onChange: (next: Filters) => void }) {
    return <div className={styles.question}>
        <Segments label="Bet on" value={filters.side} options={sides[subject]} onChange={side => onChange({ ...filters, side })} />
        <Segments label={subject === 'club' ? 'When the club was' : 'When his team was'} value={filters.role} options={roles} onChange={role => onChange({ ...filters, role })} />
    </div>;
}
export function Curve({ curve, up }: { curve: number[]; up: boolean }) {
    const every = Math.max(1, Math.floor(curve.length / 60)), points = curve.filter((_, i) => i % every === 0 || i === curve.length - 1);
    const low = Math.min(...points), range = Math.max(...points) - low || 1;
    return <svg className={styles.curve} data-up={up} viewBox="0 0 112 32" width="112" height="32" aria-hidden="true"><polyline points={points.map((v, i) => `${(112 * i / Math.max(1, points.length - 1)).toFixed(1)},${(30 - 28 * (v - low) / range).toFixed(1)}`).join(' ')} /></svg>;
}
export function LuckCell({ luck, roi }: { luck: Luck | null; roi: number }) {
    return luck ? <><LuckBar low={luck.low} high={luck.high} roi={roi} /><small data-luck={luck.position}>{verdict[luck.position]}</small></> : <small>Under 30 bets</small>;
}
export function OddsFilter({ filters, onChange, subject = 'club' }: {
    subject?: Subject;
    filters: Filters;
    onChange: (next: Filters) => void;
}) {
    const root = useRef<HTMLDetailsElement>(null);
    const [min, setMin] = useState(''), [max, setMax] = useState(''), [error, setError] = useState('');
    const preset = bands.find(b => b.min === filters.min && b.max === filters.max && filters.upperExclusive);
    const label = preset?.label ?? (filters.min === 1 && filters.max === Infinity ? 'Any odds' : `${filters.min === 1 ? 'Any' : filters.min} – ${filters.max === Infinity ? 'Any' : filters.max}`);
    return <details className="fa-odds" ref={root}><summary><span>{subject === 'club' ? 'Club odds' : 'His team’s odds'}</span><strong>{label}</strong><span aria-hidden="true">⌄</span></summary><div className="fa-odds-pop"><p>The odds on {subject === 'club' ? 'the club' : 'his team'} to win, whichever side you bet on.</p><div className="fa-band-grid"><button aria-pressed={filters.min === 1 && filters.max === Infinity && !filters.upperExclusive} onClick={() => { onChange({ ...filters, min: 1, max: Infinity, upperExclusive: false }); root.current!.open = false; }}>Any odds</button>{bands.map(b => <button key={b.min} aria-pressed={preset === b} onClick={() => { onChange({ ...filters, min: b.min, max: b.max, upperExclusive: true }); root.current!.open = false; }}>{b.label}</button>)}</div><form onSubmit={e => { e.preventDefault(); const lo = min === '' ? 1 : Number(min), hi = max === '' ? Infinity : Number(max); if (!Number.isFinite(lo) || lo < 1 || (min !== '' && lo <= 1) || Number.isNaN(hi) || (max !== '' && !Number.isFinite(hi)) || hi <= 1 || hi < lo) {
        setError('Enter decimal odds above 1.00, with maximum at least the minimum.');
        return;
    } setError(''); onChange({ ...filters, min: lo, max: hi, upperExclusive: false }); root.current!.open = false; }}><label>From<input value={min} onChange={e => setMin(e.target.value)} type="number" min="1.01" step="any" placeholder="Any"/></label><label>To<input value={max} onChange={e => setMax(e.target.value)} type="number" min="1.01" step="any" placeholder="Any"/></label><button>Apply</button></form>{error && <p role="alert">{error}</p>}<small>Preset upper limits belong to the next band. Custom limits are inclusive.</small></div></details>;
}
/** Everything under the filters of one record: the answer, the chart, the splits and every bet. */
export function RecordBody({ subject, rows, filters, update, rowsWith, extra }: { subject: Subject; rows: Observation[]; filters: Filters; update: (next: Filters) => void; rowsWith: (next: Filters) => Observation[]; extra?: ReactNode }) {
    const [limit, setLimit] = useState(25), stats = summary(rows), luck = luckSummary(rows);
    return <>
 <div className={styles.stats}>
  <div><span>ROI</span><strong className={cls(stats.roi)}>{stats.bets ? `${signed(stats.roi)}%` : '—'}</strong><LuckCell luck={luck.luck} roi={stats.roi}/></div>
  <div><span>Profit at 1u a match</span><strong className={cls(stats.profit)}>{signed(stats.profit)}u</strong><small>Largest fall {stats.drawdown.toFixed(1)}u</small></div>
  <div><span>Won vs expected</span><strong className={cls(luck.wonAbove)}>{signed(luck.wonAbove)}</strong><small>{stats.wins} won, {luck.expected.toFixed(1)} expected by the odds</small></div>
  <div><span>Bets</span><strong>{fmt(stats.bets)}</strong><small>Results: {stats.results.W}W {stats.results.D}D {stats.results.L}L</small></div>
 </div>
 {luck.luck && <p className={styles.answer}>{backing[subject][filters.side]} in these {fmt(stats.bets)} matches returned {signed(stats.roi)}%. Luck alone would give anything from {signed(luck.luck.low)}% to {signed(luck.luck.high)}%, {luck.luck.position === 'inside' ? 'so luck could explain it' : `so this is ${luck.luck.position} what luck usually explains. It is still a past record, not a forecast`}.</p>}
 <Chart rows={rows}/><div className={`fa-breakdowns ${styles.breakdowns}`}><section><h3>By season</h3><div className="fa-table-wrap"><table><thead><tr><th>Season</th><th>Bets</th><th>Profit</th><th>ROI</th></tr></thead><tbody>{[...new Set(rows.map(r => r.season))].reverse().map(s => { const a = summary(rows.filter(r => r.season === s)); return <tr key={s}><td><button onClick={() => update({ ...filters, season: s })}>{shortSeason(s)}</button></td><td>{a.bets}</td><td className={cls(a.profit)}>{signed(a.profit)}u</td><td className={cls(a.roi)}>{signed(a.roi)}%</td></tr>; })}</tbody></table></div></section>{extra}<section><h3>{subject === 'club' ? 'By club odds' : 'By his team’s odds'}</h3><div className="fa-table-wrap"><table><thead><tr><th>Odds</th><th>Bets</th><th>Profit</th><th>ROI</th></tr></thead><tbody>{bands.map(b => { const a = summary(rowsWith({ ...filters, min: b.min, max: b.max, upperExclusive: true })); return <tr key={b.min}><td><button onClick={() => update({ ...filters, min: b.min, max: b.max, upperExclusive: true })}>{b.label}</button></td><td>{a.bets}</td><td className={cls(a.profit)}>{a.bets ? `${signed(a.profit)}u` : '—'}</td><td className={cls(a.roi)}>{a.bets ? `${signed(a.roi)}%` : '—'}</td></tr>; })}</tbody></table></div></section></div>
 <section className="fa-ledger"><h3>Every bet</h3><p className="fa-filter-note">90-minute results. {backing[subject][filters.side]}, 1u each. Largest winning bet: {signed(stats.largestWin)}u.</p><div className="fa-table-wrap"><table className="fa-match-table"><thead><tr><th>Date / fixture</th><th>Team role</th><th>Team odds</th><th>Selection backed</th><th>Price</th><th>Profit</th></tr></thead><tbody>{rows.slice().reverse().slice(0, limit).map(r => <tr key={r.id}><td className="fa-match-fixture"><small>{r.date} · {shortSeason(r.season)}</small><strong>{r.home} {r.hg}–{r.ag} {r.away}</strong></td><td className="fa-match-role"><span className="fa-cell-label">Team role</span><span className="fa-role-badge">{r.role === 'level' ? 'Equal prices' : r.role}</span></td><td className="fa-match-team-price"><span className="fa-cell-label">Team odds</span>{priceText(r.teamOdds)}</td><td className="fa-match-selection"><span className="fa-cell-label">Selection backed</span>{filters.side === 'draw' ? 'Draw' : filters.side === 'opponent' ? r.opponent : r.team}</td><td className="fa-match-price"><span className="fa-cell-label">Backed price</span>{priceText(r.price)}<small>{priceBasisLabel(r.basis)}</small></td><td className={`fa-match-profit ${cls(r.profit)}`}><span className="fa-cell-label">Net profit</span>{signed(r.profit, 2)}u<small>{r.won ? 'Won' : 'Lost'}</small></td></tr>)}</tbody></table></div>{rows.length > limit && <button className="fa-more" onClick={() => setLimit(limit + 25)}>Show 25 more matches ({rows.length - limit} remaining)</button>}</section>
 <p className="fa-filter-note">Past results, not a forecast. {subject === 'club' ? 'Clubs' : 'Managers'} share matches, so do not add two records together.</p></>;
}
