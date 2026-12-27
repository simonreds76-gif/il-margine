"use client";

import PlayerPortrait from "@/components/PlayerPortrait";
import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import PageHeading from "@/components/PageHeading";
import { ukFootballBookLogo, ukFootballBookName } from "@/lib/football-uk-prices";
import { ClubCrest } from "./ClubCrest";
import { competitions, isDailyBoard, type LabBoardView, type LabFixture, type LabPlayer, type LabTeam } from "./daily-board-data";
import { BookMark } from "./PitchOdds";
import { PenaltyPanel } from "./PenaltyPanel";
import { ScorerPricingClock } from "./ScorerPricingClock";
import { LikelyScorers, mostLikely } from "./LikelyScorers";
import { evTone, isScorerKeeper, reviewEvPercent, scorerComparison, scorerVerdict, signedMetric, snapshotMaxAge } from "./scorer-comparison";
import { FixturePitch, PitchKey } from "./TacticalPitch";
import "./lab-board.css";
import { BETWEEN_ROUNDS_TEXT, emptyBoardMessage } from "./empty-board-copy";

const london = "Europe/London";
const timeFormatter = new Intl.DateTimeFormat("en-GB", { timeZone: london, hour: "2-digit", minute: "2-digit" });
const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: london, year: "numeric", month: "2-digit", day: "2-digit" });
const dayLabel = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: london });
const stampFormatter = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: london });
const dateOnly = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const valid = (s?: string | null): s is string => !!s && Number.isFinite(Date.parse(s));
const clock = (s?: string | null) => valid(s) ? timeFormatter.format(new Date(s)) : "—";
const stamp = (s?: string | null) => valid(s) ? stampFormatter.format(new Date(s)) + " UK" : "not recorded";
const fold = (value: string) => value.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
const slugOf = (f: LabFixture) => f.href.split("/").pop()!;
const hasXI = (f: LabFixture) => f.lineupStatus !== "pending" && f.teams.every(t => t.players.length === 11);
const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

type Choice = { side: number; name: string };

function assess(p: LabPlayer, f: LabFixture, now: number) {
  const result = scorerComparison(p, { now, kickoff: Date.parse(f.kickoffUtc), changed: Date.parse(f.lineupChangedAt ?? "") });
  return { ...result, verdict: scorerVerdict(result) };
}

function LineupChip({ fixture, started }: { fixture: LabFixture; started: boolean }) {
  const state = started ? "started" : fixture.lineupStatus === "confirmed" ? "confirmed" : hasXI(fixture) ? "expected" : "pending";
  return <span className="lb-chip" data-state={state}>{state === "started" ? "Kicked off, pre-match odds" : state === "confirmed" ? (fixture.positionsEstimated ? "Confirmed XIs, positions estimated" : "Confirmed XIs")
    : state === "expected" ? (fixture.lineupSource === "last_league_eleven" ? "Projected XIs, from the last league line-ups" : "Expected XIs") : "XIs pending"}</span>;
}

function PlayerPanel({ fixture: f, team, side, player: p, now, close }: { fixture: LabFixture; team: LabTeam; side: number; player: LabPlayer; now: number; close: () => void }) {
  const a = assess(p, f, now), keeper = isScorerKeeper(p.role);
  const book = a.quote ? ukFootballBookName(a.quote.bookmaker) : null;
  const prices = (p.atgPrices ?? []).filter(q => Date.parse(q.capturedAt) < Date.parse(f.kickoffUtc));
  return <aside id="lab-player" className="lb-player" tabIndex={-1} aria-label={`${p.name} goalscorer prices`}>
    <header><span className="lb-face"><PlayerPortrait name={p.name} src={p.image} size={56}/></span>
      <div><h3>{p.name}</h3><p>{[team.name, p.role, f.lineupStatus === "confirmed" ? "Confirmed starter" : "Expected starter"].filter(Boolean).join(" · ")}</p></div>
      <button type="button" className="lb-close" aria-label="Close player prices" onClick={close}>×</button></header>
    <section className="lb-form" aria-label={f.competition + " player stats"}>
      <h4>{f.competition} this season</h4>
      {p.form && p.form.appearances > 0 ? <dl>{[["Appearances", p.form.appearances], ["Goals", p.form.goals], ["Shots", p.form.shots], ["On target", p.form.onTarget]].map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{value ?? "—"}</dd></div>)}</dl>
        : <p>No recorded appearances in this competition.</p>}
    </section>
    {keeper ? <p className="lb-hold">Goalkeepers are not priced in the goalscorer market.</p> : <>
      <dl className="lb-verdict">
        <div><dt>Best UK price</dt><dd>{a.quote ? <><BookMark bookName={book} logo={ukFootballBookLogo(a.quote.bookmaker)} />{a.quote.decimal.toFixed(2)}</> : "—"}
          <small>{a.quote ? `${book} · checked ${stamp(a.quote.capturedAt)}` : "No recorded UK odds"}</small></dd></div>
        <div className="lb-fair"><dt>Our fair</dt><dd>{a.displayFair?.toFixed(2) ?? "—"}
          <small>{a.displayFair ? `${(100 / a.displayFair).toFixed(1)}% to score, assuming a start` : a.reason || "No forecast for this XI"}</small></dd></div>
        {a.verdict.tier === "comparison" && <div data-tone={evTone(a.verdict.ev)}><dt>EV at this price</dt><dd>{signedMetric(a.verdict.ev, "%")}<small>Current comparison</small></dd></div>}
        {a.verdict.tier === "descriptive" && <div className="lb-descriptive"><dt>Price gap</dt><dd>{signedMetric(a.verdict.gap, "%")}<small>For information only</small></dd></div>}
      </dl>
      {a.reason && <p className="lb-hold"><strong>Not compared.</strong> {a.reason}.{a.verdict.tier === "descriptive" && " The gap above only compares the two numbers shown. It is not a tip."}</p>}
      {a.edge && a.edge.ev >= reviewEvPercent && <p className="lb-hold">Large gap. Recheck the price and the line-up before relying on it.</p>}
      {p.signal && <p className="lb-signal"><strong>Published signal.</strong> {ukFootballBookName(p.signal.bookmaker)} {p.signal.decimal.toFixed(2)} against our fair {p.signal.fair.toFixed(2)}, issued {stamp(p.signal.issuedAt)}.</p>}
      {prices.length > 1 && <table className="lb-books"><caption>UK bookmakers, last recorded price</caption><tbody>{prices.map(q => {
        const name = ukFootballBookName(q.bookmaker);
        return <tr key={q.bookmaker}><th scope="row"><BookMark bookName={name} logo={ukFootballBookLogo(q.bookmaker)} />{name}</th>
          <td>{q.decimal.toFixed(2)}</td><td>{clock(q.capturedAt)}</td></tr>;
      })}</tbody></table>}
    </>}
    {p.penaltyGuideRank && p.penaltyGuideHref && <p className="lb-note">Penalties: <Link prefetch={false} href={p.penaltyGuideHref}>
      {p.penaltyGuideRank === 1 ? "first choice in the club guide" : `highest listed taker in this XI (choice ${p.penaltyGuideRank})`}</Link></p>}
    {!keeper && <ul className="lb-stamps">
      {a.displayFair !== null && <li>Model priced {stamp(p.fairAt)}</li>}
      {a.displayFair !== null && <li>Player history through {valid(p.inputThrough) ? dateOnly.format(new Date(p.inputThrough)) : "an unverified date"}</li>}
      {valid(p.latestLeagueAppearance) && <li>Latest league appearance {dateOnly.format(new Date(p.latestLeagueAppearance))}</li>}
      {p.expectedMinutes != null && <li>Expected minutes {Math.round(p.expectedMinutes)}</li>}
      {f.lineupStatus !== "confirmed" && <li>The XI is expected, not confirmed</li>}
    </ul>}
    <Link prefetch={false} className="lb-more" href={`${f.href}?${new URLSearchParams({ side: String(side), player: p.name })}`}>{p.name}: form and stats in the {f.competition}</Link>
  </aside>;
}

function FixturePanel({ fixture: f, now, view, setView, choice, choose }: {
  fixture: LabFixture; now: number; view: string; setView: (v: string) => void; choice: Choice | null; choose: (c: Choice | null) => void;
}) {
  const started = now >= Date.parse(f.kickoffUtc), named = hasXI(f);
  const lineup = f.lineupStatus === "confirmed" ? "confirmed" : "expected";
  const team = choice ? f.teams[choice.side] : null, player = team?.players.find(p => p.name === choice!.name) ?? null;
  return <article className="lb-fixture" aria-labelledby="lab-fixture-title">
    <header className="lb-fixture-head">
      <p className="lb-kicker">{f.competition}, {dayLabel.format(new Date(f.kickoffUtc))}, {clock(f.kickoffUtc)} UK time</p>
      <h2 id="lab-fixture-title">{f.teams.flatMap((t, i) => [
        <span key={t.name} data-side={i}><ClubCrest src={t.crest} name={t.name} size={48} eager /><b>{t.name}</b></span>,
        i === 0 && <i key="v"> v </i>])}</h2>
      <div className="lb-fixture-meta"><LineupChip fixture={f} started={started} />
        {named && <span>Line-ups checked {stamp(f.lineupObservedAt)}</span>}
        <Link prefetch={false} href={f.href}>All the stats for this match</Link></div>
    </header>
    <div className="lb-pens">{f.teams.map(t => <PenaltyPanel key={t.name} club={t.name} penalty={t.penalty} lineup={lineup} />)}</div>
    {!named ? <p className="lb-empty">The line-ups for this fixture are not in yet. Expected line-ups usually arrive within three days of kick-off, confirmed ones about an hour before.</p> : <>
      <div className="lb-viewbar"><PitchKey /><div className="lb-switch" role="group" aria-label="Line-up view">{[["pitch", "Pitch"], ["list", "List"]].map(([id, label]) =>
        <button key={id} type="button" aria-pressed={view === id} onClick={() => setView(id)}>{label}</button>)}</div></div>
      {view === "pitch" ? <FixturePitch teams={f.teams} selected={choice} onPlayer={(side, name) => choose({ side, name })} /> :
        <div className="lb-lists">{f.teams.map((t, side) => <table key={t.name} className="lb-list">
          <caption><ClubCrest src={t.crest} name={t.name} size={26} className="lb-list-crest" />{t.name} <small>{side === 0 ? "Home" : "Away"}{t.formation ? ` · ${t.formation}` : ""}</small></caption>
          <thead><tr><th scope="col">Player</th><th scope="col">UK price</th><th scope="col">Our fair</th><th scope="col">EV</th></tr></thead>
          <tbody>{t.players.map(p => {
            const a = assess(p, f, now), keeper = isScorerKeeper(p.role);
            const book = a.quote ? ukFootballBookName(a.quote.bookmaker) : null;
            return <tr key={p.id} data-selected={choice?.side === side && choice.name === p.name}>
              <th scope="row"><button type="button" aria-pressed={choice?.side === side && choice.name === p.name} onClick={() => choose({ side, name: p.name })}>{p.name}</button>
                {p.penaltyGuideRank && <span className="lb-p" title={p.penaltyGuideRank === 1 ? "First-choice penalty taker" : `Highest listed penalty taker in this XI, choice ${p.penaltyGuideRank}`}>P{p.penaltyGuideRank > 1 ? p.penaltyGuideRank : ""}</span>}
                {p.signal && <span className="lb-star" title="Published signal">Signal</span>}<small>{p.role || "Position not reported"}</small></th>
              <td>{keeper ? "—" : a.quote ? <><BookMark bookName={book} logo={ukFootballBookLogo(a.quote.bookmaker)} /><b>{a.quote.decimal.toFixed(2)}</b><span className="lb-sr"> {book}</span></> : <small>No UK price</small>}</td>
              <td className="lb-fairnum">{keeper ? "—" : a.displayFair?.toFixed(2) ?? "—"}</td>
              <td>{keeper ? <small>Not priced</small> : a.edge ? <b data-tone={evTone(a.edge.ev)}>{signedMetric(a.edge.ev, "%")}</b> : <small title={a.reason}>{a.reason ? "Not compared" : "—"}<span className="lb-reason">{a.reason}</span></small>}</td>
            </tr>;
          })}</tbody></table>)}</div>}
      <div className="lb-benches">{f.teams.map(t => <details key={t.name}><summary>{t.name} bench{t.substitutes.length ? `, ${t.substitutes.length} players` : ", not named yet"}</summary>
        <p>{t.substitutes.join(" · ") || "Substitutes have not been supplied for this fixture."}</p></details>)}</div>
    </>}
    {named && (player && team ? <PlayerPanel fixture={f} team={team} side={choice!.side} player={player} now={now} close={() => choose(null)} /> :
      <p className="lb-prompt">{choice ? "That player is no longer in this XI. " : ""}Tap a player for the odds at every UK bookmaker and his form.</p>)}
  </article>;
}

export function DailyPitchBoard({ board, boardUrl, asOf, preview = false }: { board: LabBoardView; boardUrl: string; asOf: number; preview?: boolean }) {
  const router = useRouter();
  const [now, setNow] = useState(asOf);
  const [date, setDate] = useState("");
  const [league, setLeague] = useState("all");
  const [xiOnly, setXiOnly] = useState(false);
  const [query, setQuery] = useState("");
  const [view, setView] = useState("pitch");
  const [fixtureId, setFixtureId] = useState<string | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [refreshFailed, setRefreshFailed] = useState(false);

  // The address is the source of truth for a deep link and for back/forward. Nothing is selected without it.
  const readUrl = useCallback(() => {
    const q = new URLSearchParams(window.location.search);
    const f = board.fixtures.find(x => slugOf(x) === q.get("fixture")) ?? null;
    const side = q.get("side") === "1" ? 1 : 0, name = q.get("player");
    setFixtureId(f?.id ?? null);
    setChoice(f && name && f.teams[side].players.some(p => p.name === name) ? { side, name } : null);
    const wanted = q.get("league");
    setDate(f ? f.date : q.get("date") ?? "");
    setLeague(wanted && competitions.some(([id]) => id === wanted) && (!f || f.league === wanted) ? wanted : "all");
    const id = window.location.hash.slice(1), target = id && document.getElementById(id);
    if (target instanceof HTMLDetailsElement) target.open = true;
  }, [board.fixtures]);
  useEffect(() => {
    readUrl();
    window.addEventListener("popstate", readUrl);
    window.addEventListener("hashchange", readUrl);
    return () => { window.removeEventListener("popstate", readUrl); window.removeEventListener("hashchange", readUrl); };
  }, [readUrl]);
  useEffect(() => {
    let alive = true, busy = false, last = 0;
    const controller = new AbortController();
    async function refresh() {
      if (preview || busy || document.hidden || Date.now() - last < 240_000) return;
      busy = true; last = Date.now();
      try {
        const response = await fetch(boardUrl, { signal: controller.signal, cache: "default" });
        if (!response.ok) throw new Error("Snapshot unavailable");
        const data: unknown = await response.json();
        if (!isDailyBoard(data)) throw new Error("Invalid snapshot");
        if (alive) {
          if (Date.parse(data.generatedAt ?? "") > Date.parse(board.generatedAt ?? "1970-01-01")) router.refresh();
          setRefreshFailed(false);
        }
      } catch { if (alive) setRefreshFailed(true); } finally { busy = false; }
    }
    const tick = setInterval(() => setNow(Date.now()), 30_000);
    const poll = setInterval(refresh, 300_000);
    document.addEventListener("visibilitychange", refresh);
    void refresh();
    return () => { alive = false; controller.abort(); clearInterval(tick); clearInterval(poll); document.removeEventListener("visibilitychange", refresh); };
  }, [boardUrl, board.generatedAt, preview, router]);

  const today = dayKey.format(new Date(now)), tomorrow = dayKey.format(new Date(now + 86_400_000));
  const dates = [...new Set(board.fixtures.map(f => f.date))].sort();
  const upcomingDates = dates.filter(d => d >= today);
  const activeDate = date === "all" || dates.includes(date) ? date : upcomingDates[0] ?? dates.at(-1) ?? "all";
  const dateName = (d: string) => d === today ? "Today" : d === tomorrow ? "Tomorrow" : dayLabel.format(new Date(d + "T12:00:00Z"));
  const search = fold(query.trim());
  const inScope = (f: LabFixture, d = activeDate, l = league) => (d === "all" || f.date === d) && (l === "all" || f.league === l);
  const upcoming = (f: LabFixture) => Date.parse(f.kickoffUtc) > now;
  // Within a day, fixtures that have kicked off drop below those still to come. The sort is stable, so kick-off order holds.
  const visible = board.fixtures.filter(f => inScope(f) && (!xiOnly || hasXI(f)) &&
    (!search || fold([f.competition, ...f.teams.flatMap(t => [t.name, ...t.players.map(p => p.name)])].join(" ")).includes(search)))
    .sort((a, b) => a.date.localeCompare(b.date) || Number(!upcoming(a)) - Number(!upcoming(b)));

  const rows = useMemo(() => board.fixtures.flatMap(f => f.teams.flatMap((team, side) =>
    team.players.filter(p => !isScorerKeeper(p.role)).map(p => ({ f, team, side, p, a: assess(p, f, now) })))), [board.fixtures, now]);
  const withFair = useMemo(() => new Set(rows.filter(r => r.a.displayFair != null).map(r => r.f.id)), [rows]);
  // Open on the next fixture that shows our fair odds; fall back to any named XI, then to anything listed.
  const current = visible.find(f => f.id === fixtureId) ?? visible.find(f => hasXI(f) && upcoming(f) && withFair.has(f.id))
    ?? visible.find(f => hasXI(f) && upcoming(f)) ?? visible.find(hasXI) ?? visible[0] ?? null;
  const activeChoice = current && current.id === fixtureId ? choice : null;
  const currentId = current?.id ?? null;
  // Keep the open fixture's card in view inside the fixture list, without moving the page itself.
  useEffect(() => {
    const rail = document.getElementById("lab-matches"), card = rail?.querySelector<HTMLElement>('a[aria-current="true"]');
    if (!rail || !card) return;
    const box = rail.getBoundingClientRect(), item = card.getBoundingClientRect();
    if (item.left < box.left || item.right > box.right) rail.scrollLeft += item.left - box.left - 8;
    if (item.top < box.top || item.bottom > box.bottom) rail.scrollTop += item.top - box.top - 8;
  }, [currentId]);
  const live = rows.filter(r => visible.includes(r.f) && hasXI(r.f) && now < Date.parse(r.f.kickoffUtc));
  const compared = live.filter(r => r.a.edge), above = compared.filter(r => r.a.edge!.ev > 0).sort((x, y) => y.a.edge!.ev - x.a.edge!.ev);
  // Ranked by our fair odds only. It says who is likely to score, not whose odds are worth taking.
  const ready = rows.filter(r => hasXI(r.f) && upcoming(r.f) && r.a.displayFair != null);
  const likelyHere = ready.filter(r => inScope(r.f)), likely = mostLikely(likelyHere.length ? likelyHere : ready);
  const held = live.filter(r => !r.a.edge);
  const reasons = [...held.reduce((m, r) => m.set(r.a.reason || "Not comparable", (m.get(r.a.reason || "Not comparable") ?? 0) + 1), new Map<string, number>())].sort((x, y) => y[1] - x[1]);
  const signalled = live.filter(r => r.p.signal);
  const playerMatches = search.length >= 2 ? rows.filter(r => visible.includes(r.f) && fold(r.p.name).includes(search)).slice(0, 8) : [];
  const groups = visible.reduce<{ key: string; date: string; competition: string; league: string; fixtures: LabFixture[] }[]>((list, f) => {
    const key = f.date + "|" + f.league + "|" + f.competition, group = list.find(g => g.key === key);
    if (group) group.fixtures.push(f); else list.push({ key, date: f.date, competition: f.competition, league: f.league, fixtures: [f] });
    return list;
  }, []);
  const overdue = !board.generatedAt || now - Date.parse(board.generatedAt) > snapshotMaxAge;

  function address(f: LabFixture | null, c: Choice | null, filters: { date?: string; league?: string }, push: boolean) {
    const url = new URL(window.location.href);
    for (const key of ["fixture", "side", "player"]) url.searchParams.delete(key);
    if (f) url.searchParams.set("fixture", slugOf(f));
    if (f && c) { url.searchParams.set("side", String(c.side)); url.searchParams.set("player", c.name); }
    for (const [key, value] of Object.entries(filters)) if (!value || value === "all" && key === "league") url.searchParams.delete(key); else url.searchParams.set(key, value);
    if (url.href !== window.location.href) window.history[push ? "pushState" : "replaceState"](null, "", url);
  }
  // A filter narrows the fixture list. It never opens a player, and it closes one that was open.
  function filter(next: { date?: string; league?: string }) {
    if (next.date !== undefined) setDate(next.date);
    if (next.league !== undefined) setLeague(next.league);
    setFixtureId(null); setChoice(null); setShowAll(false);
    address(null, null, { date: next.date ?? date, league: next.league ?? league }, false);
  }
  function open(f: LabFixture, c: Choice | null) {
    setFixtureId(f.id); setChoice(c);
    address(f, c, {}, true);
    if (c) requestAnimationFrame(() => { const panel = document.getElementById("lab-player"); panel?.scrollIntoView({ block: "nearest" }); panel?.focus({ preventScroll: true }); });
    else if (window.matchMedia("(max-width: 900px)").matches) requestAnimationFrame(() => document.getElementById("lab-fixture")?.scrollIntoView({ block: "start" }));
  }

  const offSeason = !preview && !overdue && !refreshFailed && board.fixtures.every(f => f.date < today);
  return <div id="lab-board"><div className="lb-wrap">
    <PageHeading title="Fair Odds Lab" icon="lab" parent={{ href: "/tools", label: "Betting tools" }}>
      <p>Pick a match to see both line-ups, the best UK odds on each player to score anytime, and our fair odds next to them.</p>
    </PageHeading>
    {preview && <p role="status" className="lb-notice">Design preview · illustrative prices, not current markets</p>}
    {(overdue || refreshFailed) && <p className="lb-notice" role="status">{overdue && board.fixtures.length === 0 ? "No recent update has arrived, so we cannot confirm the matches and odds yet."
      : overdue ? "The latest update is late. You can still see the line-ups and last odds. EV comes back with the next update."
      : "The latest update could not be loaded. These are the last line-ups and odds we have."}</p>}

    {offSeason ? <section id="lab-between" className="lb-between" aria-labelledby="lab-between-title">
      <ul className="lb-between-crests" aria-label="Leagues covered">{competitions.map(([id, name]) => <li key={id}>
        <Image unoptimized src={board.leagueImages[id]} width={40} height={40} alt="" /><span>{name}</span></li>)}</ul>
      <p className="lb-between-kicker">Between rounds</p>
      <h2 id="lab-between-title">No league matches in the next few days</h2>
      <p>{BETWEEN_ROUNDS_TEXT}</p>
      <div className="lb-between-actions">
        <Link prefetch={false} className="lb-between-primary" href="/penalty-takers">See the penalty takers</Link>
        <Link prefetch={false} href="/resources/fair-odds-lab-explained">How the Lab works</Link>
      </div>
    </section> : <>
    <div className="lb-filters">
      <div className="lb-dates" role="group" aria-label="Match date">
        {upcomingDates.map(d => { const list = board.fixtures.filter(f => inScope(f, d));
          return <button key={d} type="button" aria-pressed={activeDate === d} onClick={() => filter({ date: d })}>{dateName(d)}
            <small>{plural(list.length, "match", "matches")}, {list.filter(hasXI).length} with line-ups</small></button>; })}
        <button type="button" aria-pressed={activeDate === "all"} onClick={() => filter({ date: "all" })}>All dates<small>{plural(board.fixtures.filter(f => inScope(f, "all")).length, "match", "matches")}</small></button>
      </div>
      <div className="lb-comps" role="group" aria-label="Competition">
        {[["all", "All competitions"], ...competitions].map(([id, name]) => { const count = board.fixtures.filter(f => inScope(f, activeDate, id)).length;
          return <button key={id} type="button" aria-pressed={league === id} disabled={id !== "all" && count === 0 && league !== id} onClick={() => filter({ league: id })}>
            {id !== "all" && <Image unoptimized src={board.leagueImages[id]} width={20} height={20} alt="" />}{name}<small>{count}</small></button>; })}
      </div>
      <div className="lb-tools">
        <label className="lb-search"><span>Find a team or player</span><input type="search" value={query} placeholder="Leverkusen, Kane…"
          onChange={e => { setQuery(e.target.value); setFixtureId(null); setChoice(null); }} /></label>
        <label className="lb-check"><input type="checkbox" checked={xiOnly} onChange={e => { setXiOnly(e.target.checked); setFixtureId(null); setChoice(null); }} />Only matches with line-ups</label>
      </div>
      {playerMatches.length > 0 && <ul className="lb-found" aria-label="Players matching your search">{playerMatches.map(r => <li key={r.f.id + r.side + r.p.id}>
        <button type="button" onClick={() => open(r.f, { side: r.side, name: r.p.name })}><b>{r.p.name}</b> {r.team.name} · {dateName(r.f.date)} {clock(r.f.kickoffUtc)}</button></li>)}</ul>}
    </div>

    <div className="lb-layout">
      <nav id="lab-matches" className="lb-rail" aria-label="Fixtures">
        {groups.length === 0 && <p className="lb-empty">{emptyBoardMessage({ totalFixtures: board.fixtures.filter(f => f.date >= today).length, search, xiOnly, league })}
          {(search || xiOnly || league !== "all") && <button type="button" onClick={() => { setQuery(""); setXiOnly(false); filter({ league: "all" }); }}>Show every fixture</button>}</p>}
        {groups.map((group, i) => <section key={group.key} aria-label={`${group.competition}, ${dateName(group.date)}`}>
          {(i === 0 || groups[i - 1].date !== group.date) && activeDate === "all" && <h3 className="lb-rail-date">{dateName(group.date)}</h3>}
          <h4><Image unoptimized src={board.leagueImages[group.league] ?? "/images/placeholder-shield.svg"} width={18} height={18} alt="" />{group.competition}</h4>
          <ul>{group.fixtures.map(f => { const mine = rows.filter(r => r.f === f), named = hasXI(f);
            return <li key={f.id}><a href={`?fixture=${slugOf(f)}`} aria-current={current?.id === f.id ? "true" : undefined} data-pending={!named || undefined}
              onClick={e => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); open(f, null); }}>
              <time dateTime={f.kickoffUtc}>{clock(f.kickoffUtc)}</time>
              <span className="lb-rail-teams">{f.teams.map(t => <span key={t.name}><ClubCrest src={t.crest} name={t.name} size={24} /><b>{t.name}</b></span>)}</span>
              <span className="lb-rail-state" data-state={now >= Date.parse(f.kickoffUtc) ? "started" : f.lineupStatus === "confirmed" ? "confirmed" : named ? "expected" : "pending"}>
                {now >= Date.parse(f.kickoffUtc) ? "Kicked off" : f.lineupStatus === "confirmed" ? "Confirmed" : named ? "Expected" : "XI pending"}
                {named && <small>{mine.filter(r => r.a.quote).length}/{mine.length} priced</small>}</span>
            </a></li>; })}</ul>
        </section>)}
      </nav>
      <div id="lab-fixture" className="lb-stage">{current ? <ScorerPricingClock key={current.id} kickoff={current.kickoffUtc} changed={current.lineupChangedAt}
        asOf={now} boardAt={board.generatedAt} boardUrl={boardUrl} refresh={false}>
        <FixturePanel fixture={current} now={now} view={view} setView={setView} choice={activeChoice} choose={c => open(current, c)} />
      </ScorerPricingClock> : <p className="lb-empty">Choose another date or competition to see fixtures.</p>}</div>
    </div>

    <LikelyScorers rows={likely} when={likelyHere.length ? (activeDate === "all" ? "in the coming matches" : `${dateName(activeDate) === "Today" || dateName(activeDate) === "Tomorrow" ? dateName(activeDate).toLowerCase() : `on ${dateName(activeDate)}`}`) : "in the coming matches"}
      where={league === "all" || !likelyHere.length ? null : competitions.find(([id]) => id === league)?.[1] ?? null} dateName={dateName} clock={clock} open={(f, side, name) => { if (!inScope(f)) { setDate(f.date); setLeague("all"); } open(f, { side, name }); }} />

    <section id="lab-signals" className="lb-check-section" aria-labelledby="lab-check-title">
      <header><h2 id="lab-check-title">Price check</h2>
        <p>{activeDate === "all" ? "All dates" : dateName(activeDate)}, {league === "all" ? "all competitions" : competitions.find(([id]) => id === league)?.[1]}. Starters in matches not kicked off yet, without goalkeepers.</p></header>
      <dl className="lb-counts">
        <div><dt>Players starting</dt><dd>{live.length}</dd></div>
        <div><dt>Compared</dt><dd>{compared.length}</dd></div>
        <div data-tone={above.length ? "positive" : undefined}><dt>Above our fair</dt><dd>{above.length}</dd></div>
        <div><dt>Not compared</dt><dd>{held.length}</dd></div>
      </dl>
      {reasons.length > 0 && <p className="lb-reasons"><strong>Why not compared:</strong> {reasons.slice(0, 5).map(([reason, n]) => `${reason} (${n})`).join(", ")}</p>}
      {above.length > 0 ? <><ol className="lb-above">{above.slice(0, showAll ? undefined : 6).map(({ f, side, p, a }) => <li key={f.id + side + p.id}>
        <button type="button" onClick={() => open(f, { side, name: p.name })}>
          <span className="lb-above-who"><b>{p.name}</b>{p.signal && <span className="lb-star">Signal</span>}<small>{f.teams[0].name} v {f.teams[1].name}, {dateName(f.date)} {clock(f.kickoffUtc)}</small></span>
          <span className="lb-above-price"><BookMark bookName={ukFootballBookName(a.quote!.bookmaker)} logo={ukFootballBookLogo(a.quote!.bookmaker)} /><b>{a.quote!.decimal.toFixed(2)}</b></span>
          <span className="lb-above-fair">Our fair <b>{a.displayFair!.toFixed(2)}</b></span>
          <span className="lb-above-ev" data-tone="positive">{signedMetric(a.edge!.ev, "%")}</span>
          <span className="lb-above-xi" data-state={f.lineupStatus}>{f.lineupStatus === "confirmed" ? "Confirmed XI" : "Expected XI"}</span>
        </button></li>)}</ol>
        {above.length > 6 && <button type="button" className="lb-linkish" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>{showAll ? "Show the top six" : `Show all ${above.length}`}</button>}</>
        : <p className="lb-quiet">{live.length === 0 ? "No line-ups for these matches yet, so there is nothing to compare. The matches and penalty takers are above."
          : compared.length === 0 ? `None of the ${live.length} starters can be compared right now, for the reasons above. The line-ups and last odds are still shown.`
          : `No odds are above our fair odds right now. ${plural(compared.length, "starter")} compared, ${held.length} not compared.`}</p>}
      <p className="lb-smallprint">{signalled.length > 0 ? `${plural(signalled.length, "player")} marked “Signal” ${signalled.length === 1 ? "is one of our published picks" : "are our published picks"}. ` : "None of our published picks are in these matches. "}
        Odds above our fair odds are not a tip on their own. EV is the bookmaker odds divided by our fair odds, minus 1. Expected line-ups can change.</p>
    </section>
    </>}

    <details id="lab-guide" className="lb-guide"><summary>How to read the prices</summary>
      <ul>
        <li><strong>Above the player</strong> are the best UK odds we last recorded. <strong>Below the name</strong> are our fair odds: what our model gives him to score if he starts.</li>
        <li><strong>EV</strong> appears only when both numbers are current for this exact XI: odds taken after the line-up was set and no more than 36 hours old, a forecast made after the last line-up change, and a checked player history. Green is above our fair odds, red below.</li>
        <li><strong>Not compared</strong> means one of those checks failed. We still show both numbers and say why.</li>
        <li><strong>Above 10.00</strong>, for the bookmaker’s odds or ours, we show both but no EV. In our tests against closing odds, the model’s gaps at long odds did not hold up.</li>
        <li><strong>Signal</strong> marks one of our published picks. Nothing else on this page is a pick.</li>
        <li><strong>P</strong> is the club’s first-choice penalty taker from our guide; <strong>P2</strong> or <strong>P3</strong> is the next taker in our guide who starts.</li>
      </ul>
      <p>Our fair odds are a scoring estimate, not bookmaker odds with the margin removed. <Link prefetch={false} href="/resources/fair-odds-lab-explained">How fair odds work</Link></p>
    </details>
    <p className="lb-footnote">Fair odds come from our model and assume the player starts. Offers that also pay when a substitute scores are not counted. All times are UK time.</p>
  </div></div>;
}
