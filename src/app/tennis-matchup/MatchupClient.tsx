"use client";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import LuckBar from "@/components/LuckBar";
import { atlasResearchHref } from "@/components/return-atlas/research-links.mjs";
import { playerReturns, signedRoi } from "@/lib/atlas-player-links.mjs";
import { resolveTennisPortrait } from "@/lib/tennis-portrait.mjs";
import { recordedCount } from "./runtime/core.mjs";
import { compare, countryName, findPlayer, HISTORY, RIVALRIES, VIEW, viewFromQuery, viewToQuery } from "./runtime/view.mjs";
import styles from "./Matchup.module.css";

type Player = { id: string; name: string; country: string; initials: string; index: number };
type Index = { version: string; asOf: string; players: Player[]; portraits: Record<string, { url: string }>; countries: { code: string; name: string; region: string }[]; context: unknown; historyFrom: string };
type Shard = { version: string; player: number; matches: { id: string }[]; results?: { id: string }[]; schedule?: unknown[] };
type View = { record: string; history: string; surface: string; region: string; country: string; before: string };
type Stats = Record<string, [number, number]> | null;
type Meeting = { id: string; date: string; event: string; competition?: string; surface: string; score?: string; won: boolean; odds: number; probability: number | null; p1: number; opponent: number; o1: number; o2: number; stats1: Stats; stats2: Stats; stats: Stats };
type Luck = { low: number; high: number; position: "above" | "inside" | "below" };
type Row = { label: string; lead: number | null; tone: boolean; values: { value: number | null; text: string; small?: string }[]; luck?: (Luck | null)[]; bets?: number[] };
type Result = {
  groups: { title: string; rows: Row[] }[]; h2h: { won: number; lost: number; last: Meeting | null }; meetings: Meeting[]; from: string; sides: { rows: Meeting[] }[];
  surfaces: { key: string; label: string; sides: { n: number; wins: number; losses: number; winRate: number | null; roi: number | null; bets: number }[] }[];
};
type Upcoming = { id: string; start: string; competition: string; pair: [number, number]; quote?: { odds: number[]; bookmaker: string } };
type State = { ids: [string, string]; view: View };

const date = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));
const lastName = (name: string) => name.split(" ").slice(1).join(" ") || name;
const words: Record<Luck["position"], string> = { above: "Above luck", inside: "Within luck", below: "Below luck" };
const surfaces: [string, string][] = [["all", "All"], ["outdoor-hard", "Hard"], ["indoor-hard", "Indoor"], ["clay", "Clay"], ["grass", "Grass"]];
const place = (row: Meeting) => `${row.event.replace(/\s+[–—-]\s+/g, ", ")}${row.competition ? `, ${row.competition}` : ""}`;

function Photo({ player, index, size }: { player: Player; index: Index; size: number }) {
  const [failed, setFailed] = useState("");
  const src = resolveTennisPortrait(player.name)?.src ?? index.portraits[player.id]?.url;
  // The Lab serves these photos from their source; next/image would add a paid copy of each.
  // eslint-disable-next-line @next/next/no-img-element
  return src && failed !== src ? <img src={src} alt="" width={size} height={size} decoding="async" onError={() => setFailed(src)} /> : <span className={styles.initials} aria-hidden="true">{player.initials}</span>;
}

function Picker({ label, player, players, onPick }: { label: string; player: Player; players: Player[]; onPick: (id: string) => void }) {
  const [text, setText] = useState<string | null>(null), typed = text?.trim().toLowerCase() ?? "";
  const listId = `matchup-${label.replace(/\W/g, "").toLowerCase()}`;
  const options = typed.length < 2 ? [] : players.filter(p => p.name.toLowerCase().includes(typed)).slice(0, 12);
  return <label className={styles.picker}><span className="sr-only">{label}</span>
    <input value={text ?? player.name} list={listId} autoComplete="off" spellCheck={false} onFocus={e => e.currentTarget.select()} onBlur={() => setText(null)}
      onChange={e => { const found = findPlayer(players, e.target.value); if (found && found.id !== player.id) { setText(null); onPick(found.id); } else setText(e.target.value); }} />
    <datalist id={listId}>{options.map(p => <option key={p.id} value={p.name}>{p.country}</option>)}</datalist>
  </label>;
}

function Segments({ label, value, options, onChange }: { label: string; value: string; options: [string, string][]; onChange: (next: string) => void }) {
  return <div className={styles.segment}><span>{label}</span><div role="group" aria-label={label}>{options.map(([id, text]) => <button type="button" key={id} aria-pressed={value === id} onClick={() => onChange(id)}>{text}</button>)}</div></div>;
}

function MeetingRow({ row, pair }: { row: Meeting; pair: [Player, Player] }) {
  const first = pair[0].index === row.p1, stats = first ? [row.stats1, row.stats2] : [row.stats2, row.stats1], odds = first ? [row.o1, row.o2] : [row.o2, row.o1];
  const points = (side: Stats, key: string) => { const count = recordedCount(side, key); return count === null || !side ? "–" : `${(100 * count / side[key][1]).toFixed(0)}%`; };
  const number = (side: Stats, key: string) => recordedCount(side, key) ?? "–";
  const lines: [string, (slot: number) => string | number][] = [["Odds", i => odds[i] > 1 ? odds[i].toFixed(2) : "–"], ["Service points won", i => points(stats[i], "serve")], ["Return points won", i => points(stats[i], "return")], ["Aces", i => number(stats[i], "aces")], ["Double faults", i => number(stats[i], "doubleFaults")]];
  return <details className={styles.meeting}><summary>
    <time dateTime={row.date}>{date(row.date)}</time><span><strong data-side={row.won ? 0 : 1}>{pair[row.won ? 0 : 1].name}</strong> {row.score ?? "score not recorded"}</span><small>{place(row)}</small></summary>
    <table><thead><tr><th scope="col"><span className="sr-only">Statistic</span></th>{pair.map(p => <th scope="col" key={p.id}>{lastName(p.name)}</th>)}</tr></thead><tbody>{lines.map(([label, value]) => <tr key={label}><th scope="row">{label}</th><td>{value(0)}</td><td>{value(1)}</td></tr>)}</tbody></table>
  </details>;
}

export default function MatchupClient({ indexUrl }: { indexUrl: string }) {
  const [index, setIndex] = useState<Index | null>(null), [state, setState] = useState<State | null>(null), [shards, setShards] = useState<Record<number, Shard>>({});
  const [upcoming, setUpcoming] = useState<Upcoming[]>([]), [error, setError] = useState(""), [notice, setNotice] = useState(""), [attempt, setAttempt] = useState(0), [all, setAll] = useState(false), [copied, setCopied] = useState(false);
  const base = useRef("");
  useEffect(() => {
    const controller = new AbortController(), signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]);
    base.current = new URL(".", new URL(indexUrl, window.location.origin)).href;
    // Coming matches are a bonus: the page works without them.
    const next = fetch("/api/home-fixtures", { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]) }).then(r => r.ok ? r.json() : null).catch(() => null);
    fetch(indexUrl, { signal }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then(async (data: Index) => {
      const known = ([a, b]: string[]) => { const pair = [findPlayer(data.players, a), findPlayer(data.players, b)] as (Player | null)[]; return pair[0] && pair[1] && pair[0].id !== pair[1].id ? pair as [Player, Player] : null; };
      const feed = await next, coming = ((feed?.tennis?.fixtures ?? []) as { id: string; start: string; competition: string; sides: { name: string }[]; quote?: Upcoming["quote"] }[]).flatMap(f => { const pair = f.sides.length === 2 && known(f.sides.map(s => s.name)); return pair ? [{ id: f.id, start: f.start, competition: f.competition, quote: f.quote, pair: [pair[0].index, pair[1].index] as [number, number] }] : []; }).slice(0, 8);
      if (controller.signal.aborted) return;
      const asked = viewFromQuery(window.location.search, data) as { ids: [string, string] | null; missing: boolean; view: View };
      const first = coming[0]?.pair ?? RIVALRIES.map(known).find(Boolean)?.map(p => p.index);
      if (asked.missing) setNotice("One of the players in that link is not in our records, so here is another pair.");
      setUpcoming(coming); setIndex(data); setState({ ids: asked.ids ?? [data.players[first![0]].id, data.players[first![1]].id], view: asked.ids ? asked.view : { ...VIEW } });
    }).catch(() => { if (!controller.signal.aborted) setError("The player list could not be loaded."); });
    return () => controller.abort();
  }, [indexUrl, attempt]);

  const pair = useMemo(() => index && state ? state.ids.map(id => index.players.find(p => p.id === id)!) as [Player, Player] : null, [index, state]);
  useEffect(() => {
    if (!pair || !index) return;
    const missing = pair.filter(p => !shards[p.index]);
    if (!missing.length) return;
    const controller = new AbortController();
    Promise.all(missing.map(p => fetch(`${base.current}${p.index}.json`, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) }).then(r => { if (!r.ok) throw Error(); return r.json() as Promise<Shard>; }).then(shard => { if (shard.version !== index.version || shard.player !== p.index) throw Error(); return shard; })))
      .then(found => { if (!controller.signal.aborted) setShards(old => ({ ...old, ...Object.fromEntries(found.map(s => [s.player, s])) })); })
      .catch(() => { if (!controller.signal.aborted) setError("These players’ records could not be loaded."); });
    return () => controller.abort();
  }, [pair, index, shards, attempt]);
  useEffect(() => { if (state && index) window.history.replaceState(null, "", `${window.location.pathname}?${viewToQuery(state.ids, state.view)}${window.location.hash}`); }, [state, index]);

  const ready = pair && index && pair.every(p => shards[p.index]);
  const result = useMemo(() => {
    if (!ready || !state) return null;
    const both = pair.map(p => shards[p.index]), once = (rows: { id: string }[]) => [...new Map(rows.map(row => [row.id, row])).values()];
    return compare({ ...index, matches: once(both.flatMap(s => s.matches)), results: once(both.flatMap(s => s.results ?? [])), schedules: Object.fromEntries(both.map(s => [s.player, s.schedule ?? []])) }, pair.map(p => p.index), state.view) as unknown as Result;
  }, [ready, state, pair, index, shards]);

  if (error) return <p className={styles.empty} role="alert">{error} <button type="button" onClick={() => { setError(""); setAttempt(attempt + 1); }}>Try again</button></p>;
  if (!index || !state || !pair) return <div className={styles.waiting} role="status">Loading players…</div>;

  const { view } = state, change = (next: Partial<View>) => setState({ ...state, view: { ...view, ...next } }), pick = (ids: [string, string]) => { setState({ ids, view }); setNotice(""); setAll(false); };
  const choose = (slot: 0 | 1, id: string) => pick(id === state.ids[1 - slot] ? [state.ids[1], state.ids[0]] : slot ? [state.ids[0], id] : [id, state.ids[1]]);
  const next = upcoming.find(f => f.pair.includes(pair[0].index) && f.pair.includes(pair[1].index)), quote = next?.quote && (next.pair[0] === pair[0].index ? next.quote.odds : [...next.quote.odds].reverse());
  const suggestions = (upcoming.length ? upcoming.map(f => f.pair.map(i => index.players[i])) : RIVALRIES.map(names => names.map(name => findPlayer(index.players, name)))).filter((p): p is [Player, Player] => Boolean(p[0] && p[1]));
  const h2h = view.record === "h2h", regions = [...new Set(index.countries.map(c => c.region))].sort(), countries = index.countries.map(c => ({ ...c, name: countryName(c) })).filter(c => view.region === "all" || c.region === view.region).sort((a, b) => a.name.localeCompare(b.name));
  const where = view.country !== "all" ? countries.find(c => c.code === view.country)?.name : view.region === "all" ? "anywhere" : view.region;
  const score = result?.h2h, lead = score && score.won !== score.lost ? pair[score.won > score.lost ? 0 : 1] : null;

  return <section className={styles.tool} aria-label="Player comparison">
    <div className={styles.chips} role="group" aria-label={upcoming.length ? "Coming matches" : "Popular pairs"}><span>{upcoming.length ? "Coming up" : "Popular pairs"}</span>{suggestions.map(([a, b]) => <button type="button" key={a.id + b.id} aria-pressed={state.ids.includes(a.id) && state.ids.includes(b.id)} onClick={() => pick([a.id, b.id])}>{lastName(a.name)} v {lastName(b.name)}</button>)}</div>
    {notice && <p className={styles.notice} role="status">{notice}</p>}
    <div className={styles.versus}>
      {pair.map((player, i) => { const page = playerReturns(player.id); return <div key={i} className={styles.side} data-side={i}>
        <Photo player={player} index={index} size={92} />
        <div><Picker label={i ? "Second player" : "First player"} player={player} players={index.players} onPick={id => choose(i as 0 | 1, id)} /><p>{player.country}{page && <> · <Link href={page.href} prefetch={false}>Betting record {signedRoi(page.roi)}</Link></>}</p></div>
      </div>; })}
      <div className={styles.score}>{score ? <><strong><span data-side="0">{score.won}</span><i>–</i><span data-side="1">{score.lost}</span></strong>
        <p>{lead ? `${lastName(lead.name)} leads` : score.won ? "All square" : "Never met on record"}</p>{score.last && <small>Last: {lastName(pair[score.last.won ? 0 : 1].name)}, {date(score.last.date)}</small>}</> : <p>Loading…</p>}
        <button type="button" onClick={() => pick([state.ids[1], state.ids[0]])} aria-label="Swap players">⇄ Swap</button></div>
    </div>
    {next && <p className={styles.next}><span>Next: {next.competition}, {new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/London" }).format(new Date(next.start))} UK</span>{quote && <span>{next.quote!.bookmaker}: <b>{quote[0].toFixed(2)}</b> {lastName(pair[0].name)}, <b>{quote[1].toFixed(2)}</b> {lastName(pair[1].name)}</span>}</p>}

    <div className={styles.panel}>
      <div className={styles.question}>
        <Segments label="Compare" value={view.record} options={[["profiles", "All their matches"], ["h2h", "Only when they met"]]} onChange={record => change({ record, history: record === "h2h" ? "archive" : VIEW.history })} />
        <Segments label="Surface" value={view.surface} options={surfaces} onChange={surface => change({ surface })} />
      </div>
      <details className={styles.filters}><summary><span>Filters</span><small>{HISTORY[view.history as unknown as keyof typeof HISTORY]}, {where}{view.before ? `, before ${date(view.before)}` : ""}</small></summary><div>
        <label>Period<select value={view.history} onChange={e => change({ history: e.target.value })}>{["12", "24", "36", "archive"].map(key => <option key={key} value={key}>{HISTORY[key as unknown as keyof typeof HISTORY]}</option>)}</select></label>
        <label>Region<select value={view.region} onChange={e => change({ region: e.target.value, country: "all" })}><option value="all">Anywhere</option>{regions.map(r => <option key={r}>{r}</option>)}</select></label>
        <label>Country played in<select value={view.country} onChange={e => change({ country: e.target.value })}><option value="all">Any country</option>{countries.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}</select></label>
        <label>Matches before<input type="date" min="1990-01-02" max={index.asOf} value={view.before || index.asOf} onChange={e => change({ before: e.target.value && e.target.value < index.asOf ? e.target.value : "" })} /></label>
      </div></details>
    </div>

    {!result ? <div className={styles.waiting} role="status">Loading both records…</div> : <>
      <div className={styles.bar}><p aria-live="polite">{h2h ? "Only the matches they played against each other" : "Each player against everyone"}, {date(result.from)} to {date(index.asOf)}.</p>
        <span><button type="button" onClick={() => { void navigator.clipboard?.writeText(window.location.href).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); }}>{copied ? "Link copied" : "Copy link"}</button><button type="button" onClick={() => setState({ ids: state.ids, view: { ...VIEW } })}>Reset</button></span></div>
      <table className={styles.table}><caption className="sr-only">{pair[0].name} and {pair[1].name} side by side</caption>
        <thead><tr><th scope="col">{pair[0].name}</th><th scope="col"><span className="sr-only">Measure</span></th><th scope="col">{pair[1].name}</th></tr></thead>
        {result.groups.map(group => <tbody key={group.title}><tr className={styles.group}><th scope="colgroup" colSpan={3}>{group.title}</th></tr>
          {group.rows.map(row => { const cell = (i: 0 | 1) => { const v = row.values[i], none = v.value === null || v.value === undefined; return <td data-lead={row.lead === i || undefined} data-none={none || undefined} data-tone={row.tone && !none ? (v.value! >= 0 ? "up" : "down") : undefined}><b>{v.text}</b>{row.luck?.[i] && <LuckBar low={row.luck[i]!.low} high={row.luck[i]!.high} roi={v.value!} />}{row.bets ? <small>{row.luck?.[i] ? `${words[row.luck[i]!.position]}, ${row.bets[i]} bets` : row.bets[i] ? `Only ${row.bets[i]} bets` : ""}</small> : v.small && <small>{v.small}</small>}</td>; };
            return <tr key={row.label}>{cell(0)}<th scope="row">{row.label}</th>{cell(1)}</tr>; })}</tbody>)}
      </table>

      <div className={styles.block}><h2>By surface</h2><p>{h2h ? "Matches against each other." : "Matches against everyone."} Choose a surface above to use it in the whole table.</p>
        <table className={styles.surfaces}><thead><tr><th scope="col">Surface</th>{pair.map(p => <th scope="col" key={p.id}>{lastName(p.name)}</th>)}</tr></thead><tbody>{result.surfaces.map(row => <tr key={row.key} data-on={view.surface === row.key || undefined}><th scope="row"><i data-surface={row.key} />{row.label}</th>{row.sides.map((s, i) => <td key={i}>{s.n ? <><b>{s.winRate!.toFixed(0)}%</b><small>{s.wins}–{s.losses}{s.bets >= 10 ? `, ROI ${signedRoi(s.roi!)}` : ""}</small></> : <small>No matches</small>}</td>)}</tr>)}</tbody></table></div>

      <div className={styles.block}><h2>Every meeting</h2>{result.meetings.length ? <>{(all ? result.meetings : result.meetings.slice(0, 6)).map(row => <MeetingRow key={row.id} row={row} pair={pair} />)}
        {result.meetings.length > 6 && !all && <button type="button" className={styles.more} onClick={() => setAll(true)}>Show all {result.meetings.length} meetings</button>}</> : <p>{score && score.won + score.lost ? "No meetings with these filters." : "They have not met in a match we have on record."}</p>}</div>

      {!h2h && <div className={styles.block}><h2>Latest matches</h2><div className={styles.latest}>{pair.map((player, i) => <div key={player.id}><h3>{player.name}</h3><table><thead><tr><th scope="col">Opponent</th><th scope="col">Odds</th><th scope="col">Result</th></tr></thead><tbody>{[...result.sides[i].rows].reverse().slice(0, 8).map(row => <tr key={row.id}><th scope="row">{index.players[row.opponent].name}<small>{date(row.date)}, {place(row)}</small></th><td>{row.odds > 1 ? row.odds.toFixed(2) : "–"}</td><td data-won={row.won}>{row.won ? "Won" : "Lost"}<small>{row.score}</small></td></tr>)}</tbody></table>
        <Link href={atlasResearchHref(player.id, null, view.surface)} prefetch={false}>All {lastName(player.name)} returns</Link></div>)}</div></div>}
    </>}
  </section>;
}
