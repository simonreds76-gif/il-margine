"use client";

import { Fragment, useMemo, useState } from "react";

import { ladderOf, middleNote, MARKETS, positionLine, rowsFor, shownNames, type Filters, type Grade, type Match, type Row, type SavesRecord, type Snapshot } from "./picks";
import PostTip from "./PostTip";
import { postedTip, selectionFor, type Bookmaker, type Posted, type TipBase } from "./post";

const uk = (iso: string, options: Intl.DateTimeFormatOptions) =>
  new Date(iso).toLocaleString("en-GB", { timeZone: "Europe/London", ...options });
const clock = (iso: string) => uk(iso, { hour: "2-digit", minute: "2-digit" });
const day = (iso: string) => uk(iso, { weekday: "short", day: "numeric", month: "short" });
const signed = (n: number, digits = 0) => `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;

const control =
  "min-h-11 w-full min-w-0 rounded-lg border border-slate-600 bg-slate-950 px-3 text-sm text-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-300";
const gradeTone: Record<Grade, string> = {
  A: "bg-emerald-400 text-emerald-950",
  B: "bg-sky-300 text-sky-950",
  C: "bg-slate-600 text-slate-100",
};
const teamsText: Record<Match["teams"], string> = { official: "Teams official", expected: "Expected teams", none: "No teams yet, usual starters only" };

function GradeMark({ grade }: { grade: Grade }) {
  return (
    <span className={`inline-flex h-6 w-6 shrink-0 items-center justify-center rounded text-xs font-bold ${gradeTone[grade]}`}>
      <span className="sr-only">Grade </span>{grade}
    </span>
  );
}

const starts = (r: Row, m: Match) => (r.start == null ? "Expected" : r.market !== "saves" && m.teams === "official" ? "Yes" : r.start === 1 ? "Yes" : `${Math.round(100 * r.start)}%`);

/** How often he beat this line in his last starts, amber when it is rare, and why a grade was held back. */
function Landed({ row }: { row: Row }) {
  return <><Hits row={row} />{row.role && <span className={`block text-xs ${row.role.moved ? "text-amber-200" : "text-slate-400"}`}>{row.role.moved ? "Moved to " : ""}{row.role.name}{row.role.last.length > 0 && `, ${row.role.over} of ${row.role.last.length} there`}</span>}{row.second && <span className="block text-xs text-amber-200">Same player, not a second tip</span>}{row.doubt && <span className="block text-xs text-amber-200">May not start: B until the teams are out</span>}</>;
}

function Hits({ row }: { row: Row }) {
  if (!row.landed) return null;
  return <span className={`block text-xs ${row.rare ? "text-amber-200" : "text-slate-400"}`}>{row.landed[0]} of last {row.landed[1]} starts{row.whole && `, ${row.whole[0]} of ${row.whole[1]} in all`}{row.rare && ", rare"}</span>;
}

function OtherOdds({ row, all }: { row: Row; all?: boolean }) {
  const others = row.odds.filter((o) => !row.shownBooks.includes(o.book));
  const rest = all ? others : others.slice(0, 4);
  const middle = row.shownOdds === row.best ? middleNote(row) : null;
  if (!rest.length) return <span className="text-slate-500">None</span>;
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-0.5">
      {rest.map((o) => (
        <span key={o.book} className={`whitespace-nowrap ${o.old ? "text-slate-500" : "text-slate-300"}`}>
          <span className="tabular-nums">{o.odds.toFixed(2)}</span> <span className="text-slate-400">{o.book}{o.old ? ` (${clock(o.read)})` : o.checked ? ` (checked ${clock(o.read)})` : ""}</span>
        </span>
      ))}
      {others.length > rest.length && <span className="whitespace-nowrap text-slate-400">and {others.length - rest.length} more</span>}
      {middle && <span className="basis-full text-slate-400">{middle}</span>}
    </span>
  );
}

/** Every line of the player in all four markets. Green is value at 5% or more at odds of 1.30 to 5.00, the range the signals use. Outside it the same value is amber: tests above 5.00 made nothing (1,060 bets, January to October 2026). */
function Ladder({ row, snapshot }: { row: Row; snapshot: Snapshot }) {
  const markets = ladderOf(snapshot, row);
  if (!markets.length) return null;
  const most = Math.max(...markets.map((m) => m.rungs.length));
  const saves = row.market === "saves";
  return (
    <section aria-label={`Every line for ${row.player}`}>
      <h3 className="mb-2 text-sm font-semibold text-white">Every line for {row.player}</h3>
      <div className="overflow-x-auto rounded-lg border border-slate-700">
        <table className="w-full text-center text-xs tabular-nums">
          <thead className="bg-slate-950 text-slate-400">
            <tr>
              <th scope="col" className="sticky left-0 z-10 bg-slate-950 px-3 py-2 text-left font-medium"><span className="sr-only">Market</span></th>
              {Array.from({ length: most }, (_, i) => <th key={i} scope="col" className="min-w-24 px-2 py-2 text-sm font-semibold text-slate-200">{i + 1}+</th>)}
            </tr>
          </thead>
          <tbody>
            {markets.map(({ market, rungs }) => (
              <tr key={market} className="border-t border-slate-800">
                <th scope="row" className="sticky left-0 z-10 bg-slate-950 px-3 py-2 text-left text-sm font-medium">{MARKETS[market]}</th>
                {Array.from({ length: most }, (_, i) => {
                  const r = rungs[i];
                  if (!r) return <td key={i} className="px-2 py-2 text-slate-600">-</td>;
                  const signal = market === row.market && r.line === row.line;
                  const tone = r.ev >= 0.05 ? (r.best >= (saves ? 1.7 : 1.3) && r.best <= (saves ? 3 : 5) ? "text-emerald-300" : "text-amber-300") : r.ev >= 0 ? "text-slate-100" : "text-rose-300";
                  return (
                    <td key={i} className={`px-2 py-2 align-top ${signal ? "bg-emerald-400/10 outline outline-1 -outline-offset-1 outline-emerald-400/60" : ""}`}>
                      <span className={`block text-sm font-bold ${tone}`}>{signed(100 * r.ev)}</span>
                      <span className="block text-slate-200">{r.best.toFixed(2)}</span>
                      <span className="block text-slate-400">{r.books[0]}{r.books.length > 1 ? ` +${r.books.length - 1}` : ""}</span>
                      <span className="block text-slate-500">Fair {r.fair < 100 ? r.fair.toFixed(2) : Math.round(r.fair)}</span>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 max-w-3xl text-xs leading-relaxed text-slate-400">
        EV first, then the best odds, the bookmaker and our fair odds. The outlined box is the signal.{" "}
        {saves ? "The model takes one line in each match, at odds of 1.70 to 3.00 and nearest to 2.00. Amber looks like value but is outside that range." : "Amber looks like value but is outside our odds range of 1.30 to 5.00: above 5.00 such bets made nothing in our tests, so do not back them on this number. Odds of 5.01 to 7.00 are on a paper test of their own. A green box that is not outlined is less value than the signal, or a line he has not hit in his last ten starts."}
        {row.boost && " Counts are his own only, so the signal box here is without Bench Boost."}
      </p>
    </section>
  );
}

function Reasons({ row, match, snapshot }: { row: Row; match: Match; snapshot: Snapshot }) {
  const what = MARKETS[row.market].toLowerCase();
  const rival = row.club === match.home ? match.away : match.home;
  const facts: [string, string][] = [
    ["Our chance", `${(100 * row.chance).toFixed(1)}%`],
    ["Lowest odds to take", row.take.toFixed(2)],
    ["First shown", `${row.first.odds.toFixed(2)}, ${day(row.first.at)} ${clock(row.first.at)}`],
  ];
  if (row.expected != null) facts.push([`Expected ${what}`, row.expected.toFixed(2)]);
  if (row.rate != null) facts.push([`Recent ${what} per 90 min`, row.rate.toFixed(2)]);
  if (row.mins != null) facts.push(["Expected minutes when starting", String(row.mins)]);
  return (
    <div className="space-y-4 text-sm">
      <Ladder row={row} snapshot={snapshot} />
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-6">
        {facts.map(([label, value]) => (
          <div key={label}><dt className="text-xs text-slate-400">{label}</dt><dd className="mt-0.5 font-medium tabular-nums">{value}</dd></div>
        ))}
      </dl>
      <div><p className="mb-1 text-xs text-slate-400">Every other bookmaker</p><OtherOdds row={row} all /></div>
      {row.market === "tackles" && (
        <p className="max-w-3xl leading-relaxed text-amber-200">Tackles did well in tests only with Bet365&apos;s substitute rule. On the player alone they about broke even (+1% on 508 bets), so they are never better than a B until 200 have settled.</p>
      )}
      {row.role && <p className="max-w-3xl leading-relaxed text-slate-300">{positionLine(row.role)}</p>}
      {row.rare && row.landed && (
        <p className="max-w-3xl leading-relaxed text-amber-200">
          Rare: he beat this line in only {row.landed[0]} of his last {row.landed[1]} starts{row.whole && `, ${row.whole[0]} of ${row.whole[1]} in all`}, so it is never better than a B.
        </p>
      )}
      {row.also && (
        <p className="max-w-3xl leading-relaxed text-amber-200">
          {row.second ? `The tip on this player is ${row.also}. Shots and shots on target win and lose together, so this one is for information only.` : `Also on the list, not a second tip: ${row.also}.`}
        </p>
      )}
      {row.matchup != null && (
        <p className="max-w-3xl leading-relaxed text-slate-300">
          Against {rival} the model moves his {what} by {signed(row.matchup, 1)} compared with an average opponent.
          {row.zone != null && ` ${rival} have recently allowed ${row.zone === 0 ? "an average number of" : `${Math.abs(row.zone)}% ${row.zone > 0 ? "more" : "fewer"}`} ${what} to players in his part of the pitch.`}
        </p>
      )}
      {row.boost && (
        <p className="max-w-3xl leading-relaxed text-amber-200">
          Only worth it at Grosvenor with Bench Boost, where his replacement&apos;s {what} count too. The chance shown includes the replacement. These picks have their own results line, Bench Boost.
        </p>
      )}
    </div>
  );
}

export default function Board({ snapshot, saves, badges, bases, post }: {
  snapshot: Snapshot; saves: { at: string; record: SavesRecord } | null; badges: Record<string, string>; bases: Record<string, TipBase>; post: { bookmakers: Bookmaker[]; posted: Posted[] } | null;
}) {
  const [filters, setFilters] = useState<Filters>({ grade: "AB", match: "all", market: "all", book: "all", search: "" });
  const [open, setOpen] = useState<string | null>(null);
  const [posting, setPosting] = useState<string | null>(null);
  const [posted, setPosted] = useState<Posted[]>(post?.posted ?? []);
  const isUp = (r: Row) => !!postedTip(posted, bases[r.id], selectionFor(r));
  const postButton = (r: Row) => post && (
    <button type="button" aria-expanded={posting === r.id} aria-label={`${isUp(r) ? "Posted" : "Post"} ${r.player}, ${selectionFor(r)}`} onClick={() => setPosting(posting === r.id ? null : r.id)}
      className={`min-h-11 whitespace-nowrap rounded-lg px-3 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-300 ${isUp(r) ? "text-slate-300" : "border border-emerald-400 text-emerald-200 hover:bg-emerald-400/10"}`}>
      {posting === r.id ? "Close" : isUp(r) ? "Posted" : "Post"}
    </button>
  );
  const postForm = (r: Row) => post && posting === r.id && (
    <PostTip key={`${r.id}|${r.shownOdds}|${r.shownBooks.join()}`} row={r} base={bases[r.id]} bookmakers={post.bookmakers} posted={posted} onPosted={(tip) => setPosted((all) => [...all, tip])} />
  );
  const set = (change: Partial<Filters>) => setFilters((f) => ({ ...f, ...change }));
  const matches = useMemo(() => new Map(snapshot.matches.map((m) => [m.id, m])), [snapshot]);
  const rows = useMemo(() => rowsFor(snapshot, filters), [snapshot, filters]);
  const small = useMemo(() => rowsFor(snapshot, { ...filters, grade: "all" }).length - rows.length, [snapshot, filters, rows]);
  const official = snapshot.matches.filter((m) => m.teams === "official").length;
  const waiting = snapshot.matches.filter((m) => m.teams === "none");
  const books = Object.keys(snapshot.reads);
  const badge = (club: string) => (
    // eslint-disable-next-line @next/next/no-img-element -- Versioned badge or local SVG.
    <img src={badges[club]} alt="" width={20} height={20} loading="lazy" className="h-5 w-5 shrink-0 object-contain" />
  );
  return (
    <>
      <section aria-label="Status" className="mb-4 rounded-xl border border-slate-700 bg-slate-900/60 p-4 text-sm leading-relaxed">
        <p>
          <strong>Updated {day(snapshot.at)}, {clock(snapshot.at)} UK.</strong>{" "}
          {snapshot.matches.length} {snapshot.matches.length === 1 ? "match" : "matches"} in the next 5 days, {official} with official teams.
        </p>
        <p className="mt-1 text-slate-300">
          First list about 07:00, new odds every hour, final signals about an hour before kick-off when teams are official. New early picks and final signals also go to Telegram. In tests the early odds held most of the value, and about half of the EV shown was real.
        </p>
        {books.length > 0 && (
          <p className="mt-1 text-xs text-slate-400">Odds read: {[...new Set(books.map((b) => snapshot.reads[b]))].map((at) => `${books.filter((b) => snapshot.reads[b] === at).join(", ")} at ${clock(at)} on ${day(at)}`).join("; ")}.</p>
        )}
        {saves ? (
          <p className="mt-1 text-xs text-slate-400">Goalkeeper saves come from GK Saves v1{saves.at && <>, updated {day(saves.at)}, {clock(saves.at)}</>}. New odds every two hours from about 10:00 to 22:00.</p>
        ) : (
          <p role="alert" className="mt-1 text-xs text-amber-200">The goalkeeper saves picks could not be loaded. This does not mean there are none. Refresh to try again.</p>
        )}
        {waiting.length > 0 && (
          <p className="mt-1 text-xs text-amber-200">No expected teams yet, so only players who started the last two matches: {waiting.map((m) => `${m.home} v ${m.away}`).join(", ")}.</p>
        )}
      </section>

      {!!snapshot.tired?.length && (
        <section aria-label="Odds too old" className="mb-4 rounded-xl border border-amber-700/70 bg-amber-400/5 p-4 text-sm leading-relaxed text-amber-100">
          <h2 className="font-semibold">Odds too old to count, check them by hand</h2>
          <ul className="mt-1 space-y-1">
            {snapshot.tired.map((t) => (
              <li key={`${t.match}${t.player}${t.market}`}>{t.player}, {t.line + 0.5}+ {MARKETS[t.market].toLowerCase()}: was {t.odds.toFixed(2)} {t.book} at {clock(t.read)}, take {t.take.toFixed(2)} or more</li>
            ))}
          </ul>
        </section>
      )}

      <section aria-label="Filters" className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        <select aria-label="Grade" className={control} value={filters.grade} onChange={(e) => set({ grade: e.target.value as Filters["grade"] })}>
          <option value="AB">Grades A and B</option><option value="A">Grade A only</option><option value="all">All grades</option>
        </select>
        <select aria-label="Match" className={control} value={filters.match} onChange={(e) => set({ match: e.target.value })}>
          <option value="all">All matches</option>
          {snapshot.matches.map((m) => <option key={m.id} value={m.id}>{day(m.kickoff)} {clock(m.kickoff)} {m.home} v {m.away}</option>)}
        </select>
        <select aria-label="Market" className={control} value={filters.market} onChange={(e) => set({ market: e.target.value })}>
          <option value="all">All markets</option>
          {Object.entries(MARKETS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select aria-label="Bookmaker" className={control} value={filters.book} onChange={(e) => set({ book: e.target.value })}>
          <option value="all">Best odds anywhere</option>
          {books.map((b) => <option key={b} value={b}>{b} only</option>)}
        </select>
        <input aria-label="Search player or club" placeholder="Player or club" className={`${control} col-span-2 sm:col-span-1`} value={filters.search} onChange={(e) => set({ search: e.target.value })} />
      </section>

      <p role="status" className="mb-2 text-sm text-slate-300">
        {rows.length} {rows.length === 1 ? "signal" : "signals"}
        {small > 0 && filters.grade !== "all" && <>, {small} lower grade hidden <button type="button" className="ml-1 min-h-11 text-emerald-200 underline underline-offset-4" onClick={() => set({ grade: "all" })}>Show all</button></>}
      </p>

      {rows.length === 0 ? (
        <p className="rounded-xl border border-slate-700 p-5 text-slate-300">No signal matches these filters.</p>
      ) : (
        <>
          <div className="hidden overflow-x-auto rounded-xl border border-slate-700 lg:block">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Player signals, best value first</caption>
              <thead className="bg-slate-900 text-xs text-slate-400">
                <tr>
                  {["Grade", "Player", "Bet", "Best odds", "Fair", "EV", "Starts", "Matchup", "Other bookmakers"].map((h, i) => (
                    <th key={h} scope="col" className={`px-3 py-3 font-medium ${i >= 3 && i <= 7 ? "text-right" : ""}`}>{h}</th>
                  ))}
                  <th scope="col" className="px-3 py-3"><span className="sr-only">Details</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const m = matches.get(r.match)!;
                  return (
                    <Fragment key={r.id}>
                      <tr className="border-t border-slate-800 align-middle hover:bg-slate-900/60">
                        <td className="px-3 py-2.5"><GradeMark grade={r.shownGrade} /></td>
                        <th scope="row" className="px-3 py-2.5 font-normal">
                          <span className="flex items-center gap-2">{badge(r.club)}<button type="button" aria-expanded={open === r.id} className="min-h-8 text-left font-semibold text-white underline decoration-slate-600 underline-offset-4 hover:decoration-emerald-300 focus-visible:outline focus-visible:outline-emerald-300" onClick={() => setOpen(open === r.id ? null : r.id)}>{r.player}</button></span>
                          <span className="mt-0.5 block text-xs text-slate-400">{day(m.kickoff)} {clock(m.kickoff)}, {m.home} v {m.away}</span>
                        </th>
                        <td className="whitespace-nowrap px-3 py-2.5">{r.line + 0.5}+ {MARKETS[r.market].toLowerCase()}{r.boost && <span className="block text-xs text-amber-200">Bench Boost only</span>}<Landed row={r} /></td>
                        <td className="px-3 py-2.5 text-right"><strong className="text-base tabular-nums text-white">{r.shownOdds.toFixed(2)}</strong><span className="block text-xs text-slate-400">{shownNames(r, clock)}</span></td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{r.fair.toFixed(2)}</td>
                        <td className="px-3 py-2.5 text-right font-semibold tabular-nums text-emerald-300">{signed(100 * r.shownEv, 1)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{starts(r, m)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-slate-300">{r.matchup == null ? "-" : signed(r.matchup)}</td>
                        <td className="px-3 py-2.5 text-xs"><OtherOdds row={r} /></td>
                        <td className="px-3 py-2.5 text-right">
                          <span className="flex items-center justify-end gap-1">{postButton(r)}
                          <button type="button" aria-expanded={open === r.id} aria-label={`All lines for ${r.player}`} className="whitespace-nowrap min-h-11 px-2 text-emerald-200 underline underline-offset-4 focus-visible:outline focus-visible:outline-emerald-300" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "Close" : "All lines"}</button></span>
                        </td>
                      </tr>
                      {posting === r.id && <tr className="bg-slate-900/60"><td colSpan={10} className="px-4 py-4">{postForm(r)}</td></tr>}
                      {open === r.id && <tr className="bg-slate-900/60"><td colSpan={10} className="px-4 py-4"><Reasons row={r} match={m} snapshot={snapshot} /></td></tr>}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>

          <ul className="space-y-3 lg:hidden">
            {rows.map((r) => {
              const m = matches.get(r.match)!;
              return (
                <li key={r.id} className="rounded-xl border border-slate-700 bg-slate-900/50 p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h2 className="flex items-center gap-2 font-semibold text-white">{badge(r.club)}<span className="min-w-0 break-words">{r.player}</span></h2>
                      <p className="mt-1 text-sm">{r.line + 0.5}+ {MARKETS[r.market].toLowerCase()}{r.boost && <span className="text-amber-200">, Bench Boost only</span>}</p>
                      <Landed row={r} />
                      <p className="mt-0.5 text-xs text-slate-400">{day(m.kickoff)} {clock(m.kickoff)}, {m.home} v {m.away}. {teamsText[m.teams]}.</p>
                    </div>
                    <GradeMark grade={r.shownGrade} />
                  </div>
                  <dl className="mt-3 grid grid-cols-4 gap-2 border-t border-slate-800 pt-3 text-sm tabular-nums">
                    <div><dt className="text-xs text-slate-400">Best odds</dt><dd className="font-bold text-white">{r.shownOdds.toFixed(2)}</dd></div>
                    <div><dt className="text-xs text-slate-400">Fair</dt><dd>{r.fair.toFixed(2)}</dd></div>
                    <div><dt className="text-xs text-slate-400">EV</dt><dd className="font-semibold text-emerald-300">{signed(100 * r.shownEv)}</dd></div>
                    <div><dt className="text-xs text-slate-400">Starts</dt><dd>{starts(r, m)}</dd></div>
                  </dl>
                  <p className="mt-2 text-xs text-slate-300">{shownNames(r, clock)}</p>
                  <div className="mt-1 text-xs"><OtherOdds row={r} /></div>
                  {post && <div className="mt-3 space-y-3">{postButton(r)}{postForm(r)}</div>}
                  <details className="mt-2"><summary className="flex min-h-11 cursor-pointer items-center text-sm text-emerald-200">All lines and why</summary><div className="pt-2"><Reasons row={r} match={m} snapshot={snapshot} /></div></details>
                </li>
              );
            })}
          </ul>
        </>
      )}

      <section aria-label="How grades did in tests" className="mt-6 rounded-xl border border-slate-700 p-4 text-sm">
        <h2 className="font-semibold">What the grades mean</h2>
        <p className="mt-1 max-w-3xl leading-relaxed text-slate-300">
          Size of the edge at the odds shown. Results are past test bets at Grosvenor&apos;s first odds, January to October 2026. The grade limits were set after seeing them, so today&apos;s signals still have to prove it. A player who beat the line in 4 of his last 20 starts or fewer, or in under 10% of all his starts with 30 or more on record, is marked rare and is never better than a B. Before the teams are out, no player under 75% likely to start is an A. Shots and shots on target of the same player are one tip: the one with less value drops to a C.
        </p>
        <ul className="mt-3 grid gap-2 sm:grid-cols-3">
          {(["A", "B", "C"] as const).map((g) => {
            const t = snapshot.tested[g];
            return (
              <li key={g} className="flex items-start gap-3 rounded-lg bg-slate-900/70 p-3">
                <GradeMark grade={g} />
                <span><span className="block">{{ A: "EV 20% or more", B: "EV 10 to 20%, or 5% and more at 2.00 or shorter", C: "EV 5 to 10%, longer than 2.00" }[g]}</span><span className="block text-xs tabular-nums text-slate-400">ROI {signed(t.roi, 1)} on {t.bets.toLocaleString("en-GB")} bets, likely range {signed(t.low)} to {signed(t.high)}</span></span>
              </li>
            );
          })}
        </ul>
        {saves && (
          <p className="mt-3 max-w-3xl leading-relaxed text-slate-300">
            Goalkeeper saves use the same limits, but the results above are not theirs. The model&apos;s own settled bets so far: {(["A", "B", "C"] as const).map((g) => `${g} ${signed(saves.record[g].roi)} on ${saves.record[g].bets}`).join(", ")}. Too few to say an A beats a B, so both start at 0.5 units.
          </p>
        )}
      </section>
    </>
  );
}
