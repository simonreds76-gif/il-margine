"use client";

import Image from "next/image";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import BookChart from "./BookChart";
import { day, hm, kickoffText, odds, span } from "./books";
import s from "./desk.module.css";
import { sideLeague } from "./leagues";
import { Age, SparkLine, SportNav, useNarrow } from "./parts";
import { API, sideQuery } from "./query";
import {
  bookIds,
  leadOf,
  movesOf,
  pickOf,
  sideBook,
  sideColor,
  sideItems,
  stakeAt,
  stakeOf,
  ticksOf,
  type Pick,
  type Side,
  type SideFile,
  type SideFilters,
  type SideItem,
  type SideRow,
} from "./side";

const stamp = (t: number, now: number) => (day(t) === day(now) ? "" : day(t) + " ") + hm(t);
const signed = (v: number, unit: string) => (v < 0 ? "−" : "+") + Math.abs(v).toFixed(1) + unit;
const sideName = (side: Side, line: number) => (side === "over" ? "Over " : "Under ") + line;
const NAMES = { corners: "Corners", cards: "Cards" };
const SORTS = [
  ["largest", "Biggest"],
  ["newest", "Newest"],
  ["soonest", "Kick-off"],
] as const;
const MARKETS = [
  ["", "Both"],
  ["corners", "Corners"],
  ["cards", "Cards"],
] as const;
const keyOf = (r: SideRow) => r.id + "/" + r.market;

function League({ raw }: { raw: string }) {
  const info = sideLeague(raw);
  return (
    <span className={s.league} title={info.label}>
      {info.flags.map((code) => (
        <Image key={code} src={"/flags/" + code + ".png"} alt="" width={16} height={11} loading="eager" unoptimized />
      ))}
      {info.label}
    </span>
  );
}

function Move({ pick }: { pick: Pick }) {
  const moved = pick.open !== pick.now || Math.abs(pick.pp) >= 0.05;
  return (
    <span className={s.price}>
      {odds(pick.open)} <em>→</em> <b>{odds(pick.now)}</b>
      {moved && (
        <i data-dir={pick.drop >= 0 ? "down" : "up"}>
          {signed(-pick.drop, "%")} · {signed(pick.pp, " pp")}
        </i>
      )}
    </span>
  );
}

function Stake({ row }: { row: SideRow }) {
  const stake = stakeOf(row);
  if (!stake) return null;
  return (
    <span className={s.stake} title="Pinnacle's biggest stake on this market">
      Max bet {stake.was && <>{stake.was} → </>}
      <b data-up={stake.up || undefined}>{stake.now}</b>
    </span>
  );
}

function Detail({ row, now, close }: { row: SideRow; now: number; close?: () => void }) {
  const [chosen, setChosen] = useState<{ line: number; side: Side } | null>(null);
  const line = chosen && row.lines.find((l) => l.line === chosen.line);
  const pick = chosen && line ? pickOf(line, chosen.side) : leadOf(row);
  const books = bookIds(pick.line).filter((b) => pick.line.books[b][pick.side]);
  const series = books.map((book) => ({
    book,
    name: sideBook(book),
    color: sideColor(book),
    points: ticksOf(pick.line.books[book][pick.side], book === "pinnacle" ? pick.line.seen : 0),
  }));
  const started = now >= row.kickoff;
  return (
    <section className={s.detail} aria-label="Match detail">
      <header>
        <div>
          <h2>
            {row.home} v {row.away}
          </h2>
          <p>
            <League raw={row.league} /> · {day(row.kickoff)} {hm(row.kickoff)} ·{" "}
            {started ? "started" : "in " + span(row.kickoff - now)}
          </p>
        </div>
        {close && (
          <button type="button" className={s.link} onClick={close}>
            Close
          </button>
        )}
      </header>
      <h3>
        <span className={s.pick}>
          <i>{NAMES[row.market]}</i>
          {sideName(pick.side, pick.line.line)}
        </span>
        <Move pick={pick} />
        <Stake row={row} />
      </h3>
      <BookChart key={pick.line.line + pick.side} series={series} kickoff={row.kickoff} focus={null} hot="" />
      <table className={s.books}>
        <thead>
          <tr>
            <th>Book</th>
            <th>Opening</th>
            <th>{started ? "Last" : "Now"}</th>
            <th>Change</th>
            <th>Last move</th>
          </tr>
        </thead>
        <tbody>
          {books.map((book) => {
            const points = pick.line.books[book][pick.side]!;
            const [first, last] = [points[0], points[points.length - 1]];
            const net = (100 * (last[1] - first[1])) / first[1];
            return (
              <tr key={book}>
                <th scope="row">
                  <label>
                    <i style={{ background: sideColor(book) }} />
                    {sideBook(book)}
                  </label>
                </th>
                <td title={"First seen " + stamp(first[0], now)}>{odds(first[1])}</td>
                <td>
                  <b>{odds(last[1])}</b>
                </td>
                <td data-dir={net < -0.005 ? "down" : net > 0.005 ? "up" : ""}>{signed(net, "%")}</td>
                <td>{points.length > 1 ? stamp(last[0], now) : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className={s.fine}>
        Pinnacle&apos;s margin-free odds for this bet are {odds(1 / chance(pick))}.{" "}
        First seen {stamp(pick.line.opened, now)}, last seen {stamp(pick.line.seen, now)}.
        {row.stakes && row.stakes.length > 1 && <> Max bet last changed {stamp(row.stakes.at(-1)![0], now)}.</>}
      </p>
      <table className={s.books + " " + s.ladder}>
        <thead>
          <tr>
            <th>Line</th>
            <th>Over</th>
            <th>Under</th>
            <th title="Change in Pinnacle's margin-free chance of over, in percentage points">Over, pp</th>
            <th title="Pinnacle's biggest stake, one figure for the whole market">Max bet</th>
          </tr>
        </thead>
        <tbody>
          {row.lines.map((l) => (
            <tr key={l.line} data-off={!l.current} title={l.current ? undefined : "Not offered at the last reading"}>
              <th scope="row">
                {l.line}
                {l.line === row.main[1] && <small> main</small>}
                {!l.current && <small> gone</small>}
              </th>
              {(["over", "under"] as const).map((side) => {
                const p = pickOf(l, side);
                return (
                  <td key={side}>
                    <button
                      type="button"
                      aria-pressed={pick.line === l && pick.side === side}
                      onClick={() => setChosen({ line: l.line, side })}
                      title={"Show " + sideName(side, l.line) + " on the graph"}
                    >
                      {p.open === p.now ? "" : odds(p.open) + " → "}
                      <b>{odds(p.now)}</b>
                    </button>
                  </td>
                );
              })}
              <td data-dir={l.fair[1] > l.fair[0] ? "down" : l.fair[1] < l.fair[0] ? "up" : ""}>
                {signed(pickOf(l, "over").pp, "")}
              </td>
              <td className={s.limit}>{stakeAt(row, l.seen) ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <table className={s.books + " " + s.ladder}>
        <caption>Every move on {sideName(pick.side, pick.line.line)}</caption>
        <thead>
          <tr>
            <th>Time</th>
            <th>Odds</th>
            <th>Change</th>
            <th>Max bet</th>
          </tr>
        </thead>
        <tbody>
          {movesOf(row, pick.line, pick.side).map((m, i, list) => {
            const net = m.was ? (100 * (m.odds - m.was)) / m.was : 0;
            return (
              <tr key={m.at}>
                <th scope="row">{stamp(m.at, now)}</th>
                <td>
                  {m.was && odds(m.was) + " → "}
                  <b>{odds(m.odds)}</b>
                </td>
                <td data-dir={net < 0 ? "down" : net > 0 ? "up" : ""}>
                  {m.was ? signed(net, "%") : i === list.length - 1 ? "Opening" : "Same odds"}
                </td>
                <td className={s.limit} data-up={m.up || undefined}>
                  {m.before && m.before + " → "}
                  <b>{m.stake ?? "—"}</b>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
const chance = (p: Pick) => (p.side === "over" ? p.line.fair[1] : 1 - p.line.fair[1]);

// Corners and cards, laid out like football and basketball: one row a match with
// the opening odds, the odds now and the drop, and the graph beside it.
export default function SideDesk() {
  const [data, setData] = useState<SideFile | null>(null);
  const [problem, setProblem] = useState("");
  const [now, setNow] = useState(0);
  const [filters, setFilters] = useState<SideFilters>({
    market: "",
    sort: "largest",
    upcoming: true,
    query: "",
    league: "",
    least: 1,
  });
  const [open, setOpen] = useState("");
  const held = useRef<number | undefined>(undefined);
  const narrow = useNarrow();
  const load = useCallback(async () => {
    try {
      const answer = await fetch(API + sideQuery(held.current), { cache: "no-store" });
      if (answer.status === 404) throw Error("Log in again to see new odds");
      if (!answer.ok) throw Error("Could not load new odds");
      if (answer.status !== 204) {
        const next = (await answer.json()) as SideFile;
        held.current = next.written;
        setData(next);
      } else if (!held.current) throw Error("The first file is not written yet");
      setProblem("");
    } catch (error) {
      setProblem(error instanceof TypeError ? "No connection" : (error as Error).message);
    }
  }, []);
  useEffect(() => {
    const tick = () => setNow(Date.now() / 1000);
    const first = window.setTimeout(() => {
      tick();
      void load();
    }, 0);
    const clock = window.setInterval(tick, 5000);
    const timer = window.setInterval(() => document.visibilityState === "visible" && void load(), 60_000);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(clock);
      window.clearInterval(timer);
    };
  }, [load]);

  const items = useMemo(() => (data ? sideItems(data.rows, filters, now) : []), [data, filters, now]);
  const leagues = useMemo(
    () =>
      [...new Set((data?.rows ?? []).map((r) => r.league))]
        .map((raw) => [raw, sideLeague(raw).label] as const)
        .sort((a, b) => a[1].localeCompare(b[1], "en")),
    [data],
  );
  const ahead = (data?.rows ?? []).filter((r) => !filters.upcoming || r.kickoff > now);
  const set = (change: Partial<SideFilters>) => setFilters((f) => ({ ...f, ...change }));
  const late = Boolean(data && now - data.written > 3600);
  const active = data?.rows.find((r) => keyOf(r) === open);
  const detail = active && (
    <Detail key={open} row={active} now={now} close={narrow ? () => setOpen("") : undefined} />
  );

  const row = (r: SideItem) => {
    const { pick } = r;
    const on = keyOf(r) === open;
    const left = r.kickoff - now;
    const uk = bookIds(pick.line).filter((b) => b !== "pinnacle" && pick.line.books[b][pick.side]);
    return (
      <li key={keyOf(r)} className={s.row} data-active={on}>
        <button type="button" className={s.main} aria-pressed={on} onClick={() => setOpen(on && narrow ? "" : keyOf(r))}>
          <span className={s.kickoff}>
            <b>{left > 6 * 86400 ? day(r.kickoff) : kickoffText(r.kickoff, now)}</b>
            <small data-soon={left > 0 && left < 3600}>
              {left <= 0 ? "started" : left > 6 * 86400 ? hm(r.kickoff) : "in " + span(left)}
            </small>
          </span>
          <span className={s.match}>
            <b>
              {r.home} v {r.away}
            </b>
            <League raw={r.league} />
          </span>
          <span className={s.move}>
            <span className={s.pick}>
              <i data-half={r.market === "cards" || undefined}>{NAMES[r.market]}</i>
              {sideName(pick.side, pick.line.line)}
            </span>
            <Move pick={pick} />
            <Stake row={r} />
          </span>
          <span className={s.who}>
            <span className={s.when}>
              {pick.line.changed > pick.line.opened ? <Age seconds={now - pick.line.changed} /> : <small>No move yet</small>}
            </span>
            <small>
              Opened {stamp(pick.line.opened, now)}
              {r.main[0] !== r.main[1] && ` · main line ${r.main[0]} → ${r.main[1]}`}
            </small>
          </span>
          <span className={s.state}>
            <SparkLine points={ticksOf(pick.line.books.pinnacle[pick.side], pick.line.seen)} />
            {uk.length > 0 && (
              <small>
                {sideBook(uk[0])} <b>{odds(pick.line.books[uk[0]][pick.side]!.at(-1)![1])}</b>
              </small>
            )}
          </span>
        </button>
        {narrow && on && detail}
      </li>
    );
  };

  return (
    <main className={s.desk}>
      <header className={s.top}>
        <h1>Odds Drop Desk</h1>
        <SportNav now="side" />
        <div className={s.status} data-state={problem || late ? "warn" : "ok"}>
          <span className={s.dot} aria-hidden="true" />
          <span role="status">
            <strong>{problem || (!data ? "Loading" : late ? "Collector is late" : "Live")}</strong>
            {data && <> · every match read {data.full ? stamp(data.full, now) : "never"}</>}
            {data && data.quick > 0 && <> · corners in the main leagues {stamp(data.quick, now)}</>}
          </span>
        </div>
      </header>
      {data && now > 0 ? (
        <>
          <div className={s.bar}>
            <div className={s.seg} role="group" aria-label="Market">
              {MARKETS.map(([id, label]) => (
                <button type="button" key={id} aria-pressed={filters.market === id} onClick={() => set({ market: id })}>
                  {label} {ahead.filter((r) => !id || r.market === id).length}
                </button>
              ))}
            </div>
            <div className={s.seg} role="group" aria-label="Sort">
              {SORTS.map(([id, label]) => (
                <button type="button" key={id} aria-pressed={filters.sort === id} onClick={() => set({ sort: id })}>
                  {label}
                </button>
              ))}
            </div>
            <div className={s.seg} role="group" aria-label="Matches">
              <button type="button" aria-pressed={filters.upcoming} onClick={() => set({ upcoming: true })}>
                Upcoming
              </button>
              <button type="button" aria-pressed={!filters.upcoming} onClick={() => set({ upcoming: false })}>
                All 24h
              </button>
            </div>
          </div>
          <div className={s.filters}>
            <input
              type="search"
              aria-label="Search"
              placeholder="Team, league or country"
              value={filters.query}
              onChange={(e) => set({ query: e.target.value })}
            />
            <select aria-label="League" value={filters.league} onChange={(e) => set({ league: e.target.value })}>
              <option value="">All leagues</option>
              {leagues.map(([raw, label]) => (
                <option key={raw} value={raw}>
                  {label}
                </option>
              ))}
            </select>
            <div className={s.seg} role="group" aria-label="Smallest move">
              {[0, 1, 2, 3].map((n) => (
                <button type="button" key={n} aria-pressed={filters.least === n} onClick={() => set({ least: n })}>
                  {n ? n + "+ pp" : "All matches"}
                </button>
              ))}
            </div>
          </div>
          <div className={s.grid}>
            <section className={s.feed} aria-label="Matches">
              <p className={s.count}>
                <strong>{items.length + (items.length === 1 ? " market" : " markets")}</strong> · Pinnacle&apos;s opening
                odds to its odds now, UK time · every match is read just before the busiest kick-offs, four times a day at most, corners in the main leagues every
                15 minutes · a move here is information, not a proven bet
              </p>
              {items.length ? (
                <ol>{items.map(row)}</ol>
              ) : (
                <p className={s.empty}>
                  Nothing matches these filters.{filters.least > 0 && " Choose All matches to see the ones that have not moved."}
                  {filters.market === "cards" && " Cards open about a day before kick-off."}
                </p>
              )}
            </section>
            {!narrow && (
              <aside className={s.side}>{detail || <p className={s.empty}>Click a match to see its graph.</p>}</aside>
            )}
          </div>
        </>
      ) : (
        <p className={s.empty} role="status">
          {problem ? "No corners and cards yet. " + problem + "." : "Loading the odds…"}
        </p>
      )}
    </main>
  );
}
