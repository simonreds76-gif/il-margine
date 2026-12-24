'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Choices, cls, CopyLink, Curve, fmt, LeagueMark, LuckCell, OddsFilter, periodText, RecordBody, searchFromQuery, shareImage, signed, venueText, withSearch } from '@/components/football-atlas/ReturnsKit';
import FootballSeasonFilter from '@/components/football-atlas/FootballSeasonFilter';
import { defaults, leagues, luckSummary, RANKING, summary, type Filters, type Fixture, type Observation, type Ranking, type Sort } from '@/components/football-atlas/football-core';
import styles from '@/components/football-atlas/ClubReturns.module.css';
import { clubRecords, fixturesByManager, inCharge, managerHistory, managerRows, managerViewFromQuery, managerViewToQuery, opponentRecords, resultRecord } from './runtime/core.mjs';
import own from './Manager.module.css';

type ManagerFixture = Fixture & { homeManager: string; awayManager: string };
type Archive = { byManager: Map<string, ManagerFixture[]>; names: Map<string, string>; managers: { id: string; name: string }[]; now: Map<string, string>; lastClub: Map<string, string>; seasons: string[]; latest: string; photos: Record<string, { file: string }> };
type View = { filters: Filters; ranking: Ranking; manager: string | null; club: string | null; against: string | null };
type Row = ReturnType<typeof summary> & ReturnType<typeof luckSummary> & { id: string; name: string };
const START: View = { filters: defaults, ranking: RANKING, manager: null, club: null, against: null };
const minimums = [0, 30, 100, 250];
const plain = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
const rowsFor = (data: Archive, id: string, f: Filters, against?: string | null, club?: string | null) => managerRows(data.byManager.get(id) ?? [], id, f, against ?? 'all', club ?? 'all', data.latest) as unknown as (Observation & { team: string })[];

function Face({ id, name, photos }: { id: string; name: string; photos: Archive['photos'] }) {
    const [failed, setFailed] = useState(false), photo = photos[id];
    // Small local files; next/image would add a paid copy of each.
    // eslint-disable-next-line @next/next/no-img-element
    return photo && !failed ? <img className={own.face} src={photo.file} alt="" width={40} height={40} loading="lazy" decoding="async" onError={() => setFailed(true)} /> : <span className={own.face} aria-hidden="true">{name.split(' ').map(part => part[0]).slice(0, 2).join('')}</span>;
}

function Record({ data, view, onChange }: { data: Archive; view: View & { manager: string }; onChange: (next: Partial<View>) => void }) {
    const dialog = useRef<HTMLDialogElement>(null), [imageState, setImageState] = useState('Share image'), [text, setText] = useState('');
    const { filters, manager: id, club, against } = view, name = data.names.get(id)!, rival = against ? data.names.get(against) : null, onClose = () => onChange({ manager: null, club: null, against: null });
    const everyone = rowsFor(data, id, defaults), rows = rowsFor(data, id, filters, against, club), clubs = clubRecords(everyone) as unknown as { club: string }[], met = opponentRecords(against ? rowsFor(data, id, filters, null, club) : rows);
    const results = resultRecord(managerHistory(data.byManager.get(id)!, id, filters, against ?? 'all', club ?? 'all', data.latest));
    useEffect(() => { const d = dialog.current!; d.showModal(); d.querySelector('h2')?.focus(); const old = document.body.style.overflow; document.body.style.overflow = 'hidden'; return () => { document.body.style.overflow = old; }; }, []);
    const update = (next: Filters) => onChange({ filters: next }), title = rival ? `${name} v ${rival}` : name;
    const save = () => { setImageState('Drawing…'); shareImage({ title, subject: 'team', path: 'manager-atlas', filters, rows, league: club ?? leagues[filters.league as keyof typeof leagues] ?? 'Managers' }).then(() => setImageState('Image ready'), e => setImageState(e?.name === 'AbortError' ? 'Share image' : 'Could not make it')).finally(() => setTimeout(() => setImageState('Share image'), 2500)); };
    const find = (value: string) => { setText(value); const found = data.managers.filter(m => plain(m.name) === plain(value.trim()) && m.id !== id); if (found.length === 1) { setText(''); onChange({ against: found[0].id }); } };
    const options = text.trim().length < 2 ? [] : data.managers.filter(m => m.id !== id && plain(m.name).includes(plain(text.trim()))).slice(0, 12);
    return <dialog aria-label={`${title} record`} className="fa-dialog" ref={dialog} onCancel={onClose} onClick={e => { if (e.target === e.currentTarget) onClose(); }}><div className="fa-dialog-inner">
        <header className={`fa-detail-heading ${styles.recordHead}`}><div className={own.who}><Face id={id} name={name} photos={data.photos} />{against && rival && <Face id={against} name={rival} photos={data.photos} />}<div><h2 tabIndex={-1}>{title}</h2><p>{rival ? `${results.W} won, ${results.D} drawn, ${results.L} lost by ${name}` : data.now.has(id) ? `In charge of ${data.now.get(id)}` : `Last with ${data.lastClub.get(id)}`}</p></div></div>
            <span className={styles.actions}><CopyLink /><button type="button" disabled={!rows.length} onClick={save}>{imageState}</button></span><button className="fa-close" onClick={onClose} aria-label="Close manager record">Close ×</button></header>
        <Choices subject="team" filters={filters} onChange={update} />
        <div className={`fa-filters ${own.filters}`}><label>Against manager{against ? <button type="button" onClick={() => onChange({ against: null })}><span>{rival}</span><b aria-hidden="true">×</b><span className="sr-only">: remove</span></button> : <><input value={text} list="manager-rivals" autoComplete="off" placeholder="Anyone" onChange={e => find(e.target.value)} /><datalist id="manager-rivals">{options.map(m => <option key={m.id} value={m.name} />)}</datalist></>}</label>
            <label>In charge of<select value={club ?? ''} onChange={e => onChange({ club: e.target.value || null })}><option value="">Every club</option>{clubs.map(c => <option key={c.club}>{c.club}</option>)}</select></label>
            <FootballSeasonFilter seasons={data.seasons} filters={filters} onChange={update} />
            <label>Venue<select value={filters.venue} onChange={e => update({ ...filters, venue: e.target.value })}><option value="all">Home and away</option><option value="home">Home</option><option value="away">Away</option></select></label><OddsFilter subject="team" filters={filters} onChange={update} /></div>
        {rows.length ? <RecordBody key={JSON.stringify([filters, against, club])} subject="team" rows={rows} filters={filters} update={update} rowsWith={next => rowsFor(data, id, next, against, club)} extra={<>
            {!against && <section><h3>Managers he met most</h3><div className="fa-table-wrap"><table><thead><tr><th>Manager</th><th>Bets</th><th>Profit</th><th>ROI</th></tr></thead><tbody>{(met as unknown as (ReturnType<typeof summary> & { id: string })[]).slice(0, 12).map(m => <tr key={m.id}><td><button type="button" onClick={() => onChange({ against: m.id })}>{data.names.get(m.id)}</button></td><td>{m.bets}</td><td className={cls(m.profit)}>{signed(m.profit)}u</td><td className={cls(m.roi)}>{signed(m.roi)}%</td></tr>)}</tbody></table></div></section>}
            <section><h3>By club managed</h3><div className="fa-table-wrap"><table><thead><tr><th>Club</th><th>Bets</th><th>Profit</th><th>ROI</th></tr></thead><tbody>{(clubRecords(rows) as unknown as (ReturnType<typeof summary> & { club: string })[]).map(c => <tr key={c.club}><td><button type="button" onClick={() => onChange({ club: c.club })}>{c.club}</button></td><td>{c.bets}</td><td className={cls(c.profit)}>{signed(c.profit)}u</td><td className={cls(c.roi)}>{signed(c.roi)}%</td></tr>)}</tbody></table></div></section>
        </>} /> : <p className={styles.loading}>{rival ? `${name} and ${rival} have no league meeting with these filters.` : 'No matches with these filters.'}</p>}
    </div></dialog>;
}

export default function ManagerClient({ indexUrl }: { indexUrl: string }) {
    const [data, setData] = useState<Archive | null>(null), [error, setError] = useState(false), [attempt, setAttempt] = useState(0);
    const [view, setView] = useState<View>(START), [ready, setReady] = useState(false), [search, setSearch] = useState(''), [limit, setLimit] = useState(30);
    const { filters, ranking } = view;
    useEffect(() => { const timer = setTimeout(() => { setView(managerViewFromQuery(window.location.search) as View); setSearch(searchFromQuery(window.location.search)); setReady(true); }, 0); return () => clearTimeout(timer); }, []);
    // The address always describes what is on screen, so it can be shared or bookmarked.
    useEffect(() => { if (!ready) return; const query = withSearch(managerViewToQuery(view), search).toString(); window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`); }, [view, search, ready]);
    useEffect(() => {
        const controller = new AbortController(), signal = () => AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]);
        const photos = fetch('/manager-atlas/portraits.json', { signal: signal() }).then(r => r.ok ? r.json() : {}).catch(() => ({}));
        fetch(indexUrl, { signal: signal() }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then(async (packed: { format: string; columns: string[]; rows: unknown[][]; managers: { id: string; name: string }[] }) => {
            if (packed.format !== 'manager-atlas-v1') throw Error();
            const fixtures = packed.rows.map(row => Object.fromEntries(packed.columns.map((key, i) => [key, row[i]])) as unknown as ManagerFixture).sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
            const seasons = [...new Set(fixtures.map(f => f.season))].sort(), lastClub = new Map<string, string>();
            for (const m of fixtures) { lastClub.set(m.homeManager, m.home); lastClub.set(m.awayManager, m.away); }
            const faces = await photos;
            if (!controller.signal.aborted) { setData({ byManager: fixturesByManager(fixtures) as unknown as Archive['byManager'], names: new Map(packed.managers.map(m => [m.id, m.name])), managers: packed.managers, now: inCharge(fixtures) as unknown as Map<string, string>, lastClub, seasons, latest: seasons.at(-1)!, photos: faces }); setError(false); }
        }).catch(() => { if (!controller.signal.aborted) setError(true); });
        return () => controller.abort();
    }, [indexUrl, attempt]);
    const rows = useMemo<Row[]>(() => !data ? [] : data.managers.filter(m => ranking.clubs === 'all' || data.now.has(m.id)).map(m => { const found = rowsFor(data, m.id, filters); return { ...m, ...summary(found), ...luckSummary(found) }; }).filter(r => r.bets >= Math.max(1, ranking.minimum)), [data, filters, ranking.clubs, ranking.minimum]);
    const visible = useMemo(() => {
        const term = plain(search.trim()), value = (r: Row) => ranking.sort === 'won' ? r.wonAbove : ranking.sort === 'profit' ? r.profit : ranking.sort === 'bets' ? r.bets : r.roi;
        return rows.filter(r => plain(r.name).includes(term) || (term.length > 2 && plain(data?.now.get(r.id) ?? data?.lastClub.get(r.id) ?? '').includes(term))).sort((a, b) => (ranking.sort === 'name' ? b.name.localeCompare(a.name) : value(b) - value(a)) * (ranking.up ? -1 : 1) || b.bets - a.bets);
    }, [rows, search, ranking.sort, ranking.up, data]);
    // Someone searched for who is not in the table: say why, and offer the record.
    const elsewhere = data && search.trim().length > 2 && !visible.length ? data.managers.filter(m => plain(m.name).includes(plain(search.trim()))).slice(0, 5) : [];
    const patch = (next: Partial<View>) => setView(v => ({ ...v, ...next })), change = (next: Partial<Filters>) => { setView(v => ({ ...v, filters: { ...v.filters, ...next } })); setLimit(30); }, rank = (next: Partial<Ranking>) => { setView(v => ({ ...v, ranking: { ...v.ranking, ...next } })); setLimit(30); };
    const judged = rows.filter(r => r.luck), above = judged.filter(r => r.luck!.position === 'above').length, below = judged.filter(r => r.luck!.position === 'below').length, chance = Math.max(1, Math.round(judged.length * .025));
    const heads: [Sort, string][] = [['name', 'Manager'], ['roi', 'ROI'], ['won', 'Won vs expected'], ['profit', 'Profit'], ['bets', 'Bets']];
    const head = (key: Sort, label: string) => <button type="button" onClick={() => rank({ sort: key, up: ranking.sort === key ? !ranking.up : false })}>{label}{ranking.sort === key && <span aria-hidden="true">{ranking.up ? ' ↑' : ' ↓'}</span>}</button>;
    const sorted = (key: Sort): 'ascending' | 'descending' | undefined => ranking.sort !== key ? undefined : ranking.up ? 'ascending' : 'descending';
    const open = (id: string) => patch({ manager: id, club: null, against: null });
    return <section className={styles.tool} aria-label="Manager returns">
        <div className={styles.panel}>
            <div className={`${styles.leagues} ${own.leagues}`} role="group" aria-label="League">{[['all', 'All five leagues'], ...Object.entries(leagues)].map(([id, name]) => <button type="button" key={id} aria-pressed={filters.league === id} onClick={() => change({ league: id })}><LeagueMark id={id} /><span>{name}</span></button>)}</div>
            <Choices subject="team" filters={filters} onChange={change} />
            <details className={styles.filters}><summary><span>Filters</span><small>{periodText(filters)} · {venueText(filters)} · {ranking.minimum}+ bets · {ranking.clubs === 'all' ? 'every manager' : 'in charge now'}</small></summary>
                <div className="fa-filters">{data && <FootballSeasonFilter seasons={data.seasons} filters={filters} onChange={change} />}
                    <label>Venue<select value={filters.venue} onChange={e => change({ venue: e.target.value })}><option value="all">Home and away</option><option value="home">Home</option><option value="away">Away</option></select></label>
                    <OddsFilter subject="team" filters={filters} onChange={change} />
                    <label>Fewest bets<select value={ranking.minimum} onChange={e => rank({ minimum: Number(e.target.value) })}>{minimums.map(n => <option key={n} value={n}>{n ? `${n}+` : 'Any'}</option>)}</select></label>
                    <label>Managers<select value={ranking.clubs} onChange={e => rank({ clubs: e.target.value as Ranking['clubs'] })}><option value="current">In charge now</option><option value="all">Everyone since 2012</option></select></label></div>
                <p>In charge now means he took his club&apos;s latest league match. A record follows the manager from club to club.</p></details>
        </div>
        {error && <p className={styles.alert} role="alert">The manager archive could not be loaded. <button type="button" onClick={() => { setError(false); setAttempt(attempt + 1); }}>Try again</button></p>}
        {!data ? !error && <p className={styles.loading} role="status">Loading manager records…</p> : <>
            <div className={styles.bar}>
                <label><span className="sr-only">Find a manager or club</span><input type="search" placeholder="Find a manager or club" value={search} onChange={e => { setSearch(e.target.value); setLimit(30); }} /></label>
                <p aria-live="polite"><strong>{visible.length}</strong> manager{visible.length === 1 ? '' : 's'}{judged.length > 0 && !search && <> · {above} returned more than luck explains, {below} less. Chance alone would give about {chance} of each.</>}</p>
                <span className={styles.actions}><CopyLink /><button type="button" onClick={() => { setView(START); setSearch(''); setLimit(30); }}>Reset</button></span>
                <label className={styles.sort}>Sort<select value={ranking.sort} onChange={e => rank({ sort: e.target.value as Sort, up: false })}>{heads.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
            </div>
            {visible.length > 0 && <table className={styles.table}><caption className="sr-only">Manager betting returns</caption>
                <thead><tr><th scope="col" aria-sort={sorted('name')}>{head('name', 'Manager')}</th><th scope="col" aria-sort={sorted('roi')}>{head('roi', 'ROI')}</th><th scope="col">Luck range</th><th scope="col" aria-sort={sorted('won')}>{head('won', 'Won vs expected')}</th><th scope="col" aria-sort={sorted('profit')}>{head('profit', 'Profit')}</th><th scope="col" aria-sort={sorted('bets')}>{head('bets', 'Bets')}</th><th scope="col">Profit curve</th></tr></thead>
                <tbody>{visible.slice(0, limit).map((r, i) => <tr key={r.id} onClick={e => { if (!(e.target as HTMLElement).closest('button')) open(r.id); }}>
                    <th scope="row"><span className={styles.rank}>{i + 1}</span><Face id={r.id} name={r.name} photos={data.photos} /><button type="button" onClick={() => open(r.id)}>{r.name}<small>{data.now.get(r.id) ?? data.lastClub.get(r.id)}</small><span className="sr-only">: open the full record</span></button></th>
                    <td className={styles.roi} data-up={r.roi >= 0}>{signed(r.roi)}%</td>
                    <td className={styles.luck}><LuckCell luck={r.luck} roi={r.roi} /></td>
                    <td data-label="Vs odds">{signed(r.wonAbove)}<small>{r.wins} won, {r.expected.toFixed(0)} expected</small></td>
                    <td data-label="Profit" className={cls(r.profit)}>{signed(r.profit)}u</td>
                    <td data-label="Bets">{fmt(r.bets)}</td>
                    <td className={styles.trend}><Curve curve={r.curve} up={r.profit >= 0} /></td>
                </tr>)}</tbody></table>}
            {!visible.length && <p className={styles.loading}>{elsewhere.length ? <>Not in this table, but we have a record: {elsewhere.map(m => <button type="button" className={own.found} key={m.id} onClick={() => open(m.id)}>{m.name}</button>)}</> : 'No managers match. Try fewer bets or more seasons.'}</p>}
            {visible.length > limit && <button type="button" className={styles.more} onClick={() => setLimit(limit + 40)}>Show {Math.min(40, visible.length - limit)} more managers</button>}
            <p className={styles.note}>1u on {filters.side === 'team' ? 'his team to win' : filters.side === 'draw' ? 'the draw' : 'the other team to win'} in every league match with recorded odds{filters.role === 'all' ? '' : ` when his team was the ${filters.role}`}. The luck range is where 95 in 100 such records would finish if every price was fair. Managers share matches, so do not add their profits together. Past results, not a forecast.</p>
        </>}
        {data && view.manager && data.names.has(view.manager) && <Record key={view.manager} data={data} view={view as View & { manager: string }} onChange={patch} />}
    </section>;
}
