"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, useTransition } from "react";
import BookChart, { type ChartSeries } from "./BookChart";
import { BOOKS, bookColor, bookName, day, hm, hms, kickoffText, odds, span } from "./books";
import s from "./desk.module.css";
import { leagueInfo } from "./leagues";
import {
  bookOrder,
  chartIndex,
  chartPoints,
  checkAt,
  context,
  coverage,
  feed,
  fixture,
  handicap,
  keyOf,
  lateMove,
  marketTag,
  nowOf,
  outOfLine,
  reversedIn,
  selection,
  selectionLabel,
  sequenceIndex,
  seriesOf,
  STEAM,
  steams,
  tallyOf,
  type Judged,
  type Leaders,
  type SplitKey,
  type Steam,
  timeScale,
  type Entry,
  type History,
  type Move,
  type Order,
  type Step,
  type Tick,
  type View,
} from "./moves";

type Run = {
  state: "running" | "complete" | "failed";
  poll: number;
  calls: number;
  due: number | null;
};
export type Snapshot = {
  run?: Run | null;
  sport: string;
  threshold: number;
  history?: History;
  leagues?: { league: string; competition: string; scheduled: number; priced: number; eligible: number }[];
  moves: Move[];
  leadIn?: Move[];
  leaders?: Leaders;
  health: {
    at: number | null;
    fixtures: number;
    total: number;
    stale: number;
    fresh: number;
    missing: number;
    scheduled?: number;
    unpolled?: number;
    priced?: number;
    flagged?: number;
    old_quote?: number;
    retained?: number;
    old_snapshot?: number;
    invalid_clock?: number;
    // The collector replays every new move against its chart record.
    chart_checked_day?: number;
    chart_failed_day?: number;
  };
};

const teams = (m: Move) => m.home + " v " + m.away;
const percent = (m: Move) => {
  const n = Number(m.drop);
  return (n > 0 ? "−" : "+") + Math.abs(n).toFixed(1) + "%";
};
const MARKETS: Record<string, Record<string, string>> = {
  football: { "1x2": "Match odds (1X2)", asian_handicap: "Asian handicap", totals: "Goals over/under" },
  basketball: { asian_handicap: "Spread", totals: "Points over/under" },
};
const PERIODS: [string, string][] = [
  ["full_time", "Full time"],
  ["half_time", "Half time"],
];
const VIEWS: [View, string][] = [
  ["review", "Drops"],
  ["steam", "Steam"],
  ["drops", "All drops"],
  ["all", "All moves"],
  ["shift", "Line moves"],
];
const SORTS: [Order, string, string][] = [
  ["newest", "Newest", "latest move first"],
  ["largest", "Biggest", "biggest drop first"],
  ["soonest", "Kick-off", "earliest kick-off first"],
];
const STATE = { held: "holding", shorter: "shorter still", drifted: "drifting back", reversed: "gone back" };

function useNow(start: number) {
  const [now, setNow] = useState(start);
  useEffect(() => {
    const tick = () => setNow(Date.now() / 1000);
    const first = window.setTimeout(tick, 0);
    const timer = window.setInterval(tick, 5000);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, []);
  return now;
}

const NARROW = "(max-width: 1100px)";
function useNarrow() {
  return useSyncExternalStore(
    (notify) => {
      const query = window.matchMedia(NARROW);
      query.addEventListener("change", notify);
      return () => query.removeEventListener("change", notify);
    },
    () => window.matchMedia(NARROW).matches,
    () => false,
  );
}

export function PollStatus({ run, missing }: { run?: Run | null; missing: boolean }) {
  const router = useRouter();
  const [pending, start] = useTransition();
  const [now, setNow] = useState(0);
  const [checked, setChecked] = useState<{ at: number; poll?: number } | null>(null);
  const cooldown = useRef(0);
  const next = useRef(0);
  const due = run?.due;
  const poll = run?.poll;
  const refresh = useCallback(() => {
    const t = Date.now() / 1000;
    if (pending || t < cooldown.current) return;
    cooldown.current = t + 60;
    next.current = Math.max(t + 60, checkAt(t, due));
    setChecked({ at: t, poll });
    setNow(t);
    start(() => router.refresh());
  }, [router, pending, poll, due]);

  useEffect(() => {
    next.current = checkAt(Date.now() / 1000, due);
  }, [due, poll]);

  useEffect(() => {
    function tick() {
      if (document.visibilityState !== "visible") return;
      const t = Date.now() / 1000;
      setNow(t);
      if (t >= next.current) refresh();
    }
    const first = window.setTimeout(tick, 0);
    const timer = window.setInterval(tick, 1000);
    document.addEventListener("visibilitychange", tick);
    window.addEventListener("focus", tick);
    window.addEventListener("pageshow", tick);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
      window.removeEventListener("focus", tick);
      window.removeEventListener("pageshow", tick);
    };
  }, [refresh]);
  const late = Boolean(run && due && now > due + 60);
  const warning = !run
    ? "No scan yet"
    : run.state !== "complete"
      ? "Last scan was interrupted"
      : late
        ? "Collector is late"
        : missing
          ? "Some fixtures were not checked"
          : "";
  const wait = checked ? Math.max(0, Math.ceil(checked.at + 60 - now)) : 0;
  return (
    <div className={s.status} data-state={warning ? "warn" : "ok"}>
      <span className={s.dot} aria-hidden="true" />
      <span role="status">
        <strong>{warning || "Live"}</strong>
        {run && <> · last scan {hms(run.poll)}</>}
        {run && late && now > 0 && <> ({span(now - run.poll)} ago)</>}
        {due && !late && <> · next about {hm(due)}</>}
      </span>
      <button
        type="button"
        disabled={pending || wait > 0}
        onClick={refresh}
        title="Check for a newer scan now. The desk also checks by itself."
      >
        {pending ? "Checking…" : wait ? "Refresh in " + wait + "s" : "Refresh"}
      </button>
    </div>
  );
}

function LeagueLabel({ m }: { m: Move }) {
  const info = leagueInfo(m.sport, m.league, m.competition);
  return (
    <span className={s.league} title={info.label}>
      {info.flags.map((code) => (
        <Image key={code} src={"/flags/" + code + ".png"} alt="" width={16} height={11} loading="eager" unoptimized />
      ))}
      {info.label}
    </span>
  );
}

const LEAD_PERIODS = [
  ["day", "24h"],
  ["week", "7 days"],
  ["all", "All"],
] as const;

const SPLITS: [SplitKey, string][] = [
  ["market", "Market"],
  ["period", "Full or half time"],
  ["size", "Size of move"],
  ["timing", "Time to kick-off"],
  ["books", "Books moving"],
];
const SPLIT_LABEL: Record<string, string> = {
  "1x2": "Match odds",
  asian_handicap: "Asian handicap",
  totals: "Over/under",
  full_time: "Full time",
  half_time: "Half time",
};
const pct = (n: number, of: number) => (of ? Math.round((100 * n) / of) + "%" : "—");
const signed = (v: number | null | undefined, unit = "%") => {
  if (v == null) return "—";
  const r = Math.round(v * 10) / 10;
  return (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(r).toFixed(1) + unit;
};
const tone = (v: number | null | undefined) =>
  v == null || Math.round(v * 10) === 0 ? undefined : v > 0 ? "down" : "up";

function JudgedCells({ j }: { j?: Judged }) {
  if (!j)
    return (
      <>
        <td>—</td>
        <td>—</td>
        <td>—</td>
        <td>—</td>
      </>
    );
  return (
    <>
      <td title={j.beat + " of " + j.closed + " beat the close"}>
        {pct(j.beat, j.closed)} <small>{j.closed ? j.closed : ""}</small>
      </td>
      <td data-dir={tone(j.clv)}>{signed(j.clv)}</td>
      <td title={j.won + " of " + j.settled + " settled won"}>
        {pct(j.won, j.settled)} <small>{j.settled ? j.settled : ""}</small>
      </td>
      <td data-dir={tone(j.roi)}>{signed(j.roi)}</td>
    </>
  );
}

const JUDGED_HEAD = (
  <>
    <th title="Moves where the odds kept shortening to kick-off, with how many have closed">Beat close</th>
    <th title="Average closing line value: post-move odds against the last odds before kick-off">CLV</th>
    <th title="Settled moves that won, with how many have settled. Full time only">Won</th>
    <th title="Profit per unit staked at the post-move odds. Full time only">ROI</th>
  </>
);

// One line on every view: who led the consensus moves in the last 24h and
// how those moves did. The full table lives in the Steam view.
function LeadStrip({ leaders, open }: { leaders?: Leaders; open: () => void }) {
  const day = leaders?.periods.day;
  if (!day || !day.waves) return null;
  const top = day.books[0];
  const all = day.overall;
  const share = top ? Math.round((100 * top.led) / Math.max(1, top.led + top.followed)) : 0;
  return (
    <button type="button" className={s.leadStrip} onClick={open} title="Open the full Who moves first table">
      <span>Last 24h · {day.waves} consensus moves</span>
      {top && (
        <span>
          <BookChip book={top.book} /> first {top.led}× ({share}%)
          {top.when_led?.settled ? (
            <>
              {" "}· ROI when leading <b data-dir={tone(top.when_led.roi)}>{signed(top.when_led.roi)}</b>{" "}
              <small>{top.when_led.settled}</small>
            </>
          ) : null}
        </span>
      )}
      {all && (
        <span>
          All: beat close <b>{pct(all.beat, all.closed)}</b> · ROI <b data-dir={tone(all.roi)}>{signed(all.roi)}</b>{" "}
          <small>{all.settled}</small>
        </span>
      )}
      <em>Full table →</em>
    </button>
  );
}

function WhoLeads({ leaders, fallback }: { leaders?: Leaders; fallback: () => ReturnType<typeof tallyOf> }) {
  const [period, setPeriod] = useState<"day" | "week" | "all">("day");
  const [split, setSplit] = useState<SplitKey>("market");
  const shown = leaders ? leaders.periods[period] : period === "day" ? fallback() : null;
  return (
    <details className={s.leaders} open>
      <summary>Who moves first</summary>
      <div className={s.seg} role="group" aria-label="Period">
        {LEAD_PERIODS.map(([k, label]) => (
          <button type="button" key={k} aria-pressed={period === k} onClick={() => setPeriod(k)}>
            {label}
          </button>
        ))}
      </div>
      {!shown ? (
        <p className={s.fine}>The running tally starts once the collector update is live. 24h is worked out here.</p>
      ) : shown.waves === 0 ? (
        <p className={s.fine}>No consensus moves in this period yet.</p>
      ) : (
        <>
          <table className={s.books}>
            <thead>
              <tr>
                <th>Book</th>
                <th title="Consensus moves where this book moved first">First</th>
                <th title="Consensus moves where this book followed another">Followed</th>
                <th title="Share of the consensus moves it took part in where it was first">First %</th>
                <th title="Typical time behind the first book when it followed">Typical delay</th>
                {JUDGED_HEAD}
              </tr>
            </thead>
            <tbody>
              {shown.books.map((b) => (
                <tr key={b.book}>
                  <th>
                    <BookChip book={b.book} />
                  </th>
                  <td>
                    <b>{b.led}</b>
                  </td>
                  <td>{b.followed}</td>
                  <td>{Math.round((100 * b.led) / Math.max(1, b.led + b.followed))}%</td>
                  <td>{b.lag == null ? "—" : "+" + span(b.lag)}</td>
                  <JudgedCells j={b.when_led} />
                </tr>
              ))}
            </tbody>
          </table>
          <p className={s.fine}>
            Beat close, CLV, Won and ROI are for the moves each book led. Small numbers show how many moves each
            figure rests on: treat anything under about 100 as noise.
          </p>
          {shown.splits && (
            <>
              <label className={s.splitBy}>
                Split all consensus moves by{" "}
                <select value={split} onChange={(e) => setSplit(e.target.value as SplitKey)}>
                  {SPLITS.map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <table className={s.books}>
                <thead>
                  <tr>
                    <th>{SPLITS.find(([k]) => k === split)?.[1]}</th>
                    <th>Moves</th>
                    {JUDGED_HEAD}
                  </tr>
                </thead>
                <tbody>
                  {shown.overall && (
                    <tr data-hot="true">
                      <th>All</th>
                      <td>{shown.overall.waves}</td>
                      <JudgedCells j={shown.overall} />
                    </tr>
                  )}
                  {shown.splits[split].map((r) => (
                    <tr key={r.key}>
                      <th>{split === "books" ? r.key + " books" : (SPLIT_LABEL[r.key] ?? r.key)}</th>
                      <td>{r.waves}</td>
                      <JudgedCells j={r} />
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          <p className={s.fine}>
            {shown.waves} consensus {shown.waves === 1 ? "move" : "moves"}, this sport only
            {leaders?.since && period === "all" && <>, since {day(leaders.since)}</>}. Books that move in the same
            second both count as first.
          </p>
        </>
      )}
    </details>
  );
}

// Time since the move is the first thing to read on a row: big, and coloured
// by how fresh it is.
function Age({ seconds }: { seconds: number }) {
  const n = Math.max(0, seconds);
  const fresh = n < 120 ? "hot" : n < 600 ? "fresh" : n < 3600 ? "recent" : "old";
  const text = n < 60 ? Math.round(n) + "s" : n < 3600 ? Math.floor(n / 60) + "m" : span(n);
  return (
    <b className={s.age} data-fresh={fresh} title="Time since the odds moved">
      {text} ago
    </b>
  );
}

function BookChip({ book, after, solo }: { book: string; after?: number; solo?: boolean }) {
  return (
    <span className={s.chip} title={bookName(book)}>
      <i style={{ background: bookColor(book) }} />
      {BOOKS[book]?.short ?? book}
      {after ? <small>+{span(after)}</small> : solo ? <small>only</small> : null}
    </span>
  );
}

function Odds({ m }: { m: Move }) {
  if (m.kind === "shift")
    return (
      <span className={s.price} title="The main line, worked out from the most balanced odds at this book">
        {m.market === "asian_handicap" ? (
          <>
            Home {handicap(m.old, "home")} <em>→</em> <b>Home {handicap(m.new, "home")}</b>
          </>
        ) : (
          <>
            Line {m.old} <em>→</em> <b>{m.new}</b>
          </>
        )}
      </span>
    );
  return (
    <span className={s.price}>
      {odds(m.old)} <em>→</em> <b>{odds(m.new)}</b>
      <i data-dir={Number(m.drop) > 0 ? "down" : "up"}>{percent(m)}</i>
    </span>
  );
}

function Pick({ m }: { m: Move }) {
  return (
    <span className={s.pick}>
      <i data-half={m.period === "half_time" || undefined}>{marketTag(m.sport, m.market, m.period)}</i>
      {m.kind === "shift" ? "Main line" : selectionLabel(m)}
    </span>
  );
}

// A small picture of where this book's odds went around the move.
function Spark({ points, at }: { points: Tick[]; at: number }) {
  const from = Math.max(points[0]?.t ?? 0, at * 1000 - 2 * 3600000);
  const shown = points.filter((p) => p.t >= from);
  if (shown.length < 2) return null;
  const to = shown.at(-1)!.t;
  const scale = timeScale(coverage([shown]), from, to, 20 * 60000, 0.08);
  const low = Math.min(...shown.map((p) => p.price));
  const high = Math.max(...shown.map((p) => p.price));
  const y = (price: number) => (high === low ? 9 : 2 + ((high - price) / (high - low)) * 14);
  let d = "";
  shown.forEach((p, i) => {
    const x = (2 + scale.x(p.t) * 60).toFixed(1);
    d += p.joined && i ? `H${x}V${y(p.price).toFixed(1)}` : `M${x} ${y(p.price).toFixed(1)}`;
  });
  return (
    <svg className={s.spark} width="64" height="18" aria-hidden="true">
      <path d={d} />
      <circle cx="62" cy={y(shown.at(-1)!.price)} r="2" />
    </svg>
  );
}

type Chosen = { fx: string; sel: string; key: string };

function Detail({
  data,
  charts,
  sequences,
  chosen,
  now,
  choose,
  close,
}: {
  data: Snapshot;
  charts: Map<string, [number, number, number, number][]>;
  sequences: Map<Move, Step[]>;
  chosen: Chosen;
  now: number;
  choose: (m: Move) => void;
  close?: () => void;
}) {
  const [hot, setHot] = useState("");
  const [off, setOff] = useState<Set<string>>(new Set());
  const [whole, setWhole] = useState(false);
  const [all, setAll] = useState(false);
  const match = data.moves.filter((m) => fixture(m) === chosen.fx);
  const priced = match.filter((m) => m.kind === "price");
  const focus = match.find((m) => keyOf(m) === chosen.key) ?? priced.find((m) => selection(m) === chosen.sel);
  if (!focus) return null;
  const options = new Map<string, Move[]>();
  for (const m of priced) {
    const id = selection(m);
    if (!options.has(id)) options.set(id, []);
    options.get(id)!.push(m);
  }
  // A line move has no odds of its own: chart the line it moved to.
  const sel = options.has(chosen.sel)
    ? chosen.sel
    : ([...options].find(([, r]) => r[0].market === focus.market && r[0].line === focus.new)?.[0] ?? chosen.sel);
  const own = options.get(sel) ?? [];
  const head = own[0] ?? focus;
  const series: ChartSeries[] = Object.keys(BOOKS).flatMap((book) => {
    const rep = own.find((m) => m.book === book);
    if (!rep) return [];
    return [
      {
        book,
        name: bookName(book),
        color: bookColor(book),
        points: chartPoints(rep, priced, charts.get(seriesOf(rep))),
      },
    ];
  });
  const quiet = Object.keys(BOOKS).filter((book) => !series.some((x) => x.book === book));
  const side = head.side === "home" ? head.home : head.side === "away" ? head.away : "";
  const order = focus.kind === "price" && Number(focus.drop) > 0 ? bookOrder(sequences.get(focus)) : [];
  const list = (whole ? match : own.concat(match.filter((m) => m.kind === "shift" && m.market === head.market)))
    .slice()
    .sort((a, b) => b.quoted - a.quoted || b.received - a.received);
  const started = now >= focus.kickoff;
  const groups = PERIODS.flatMap(([period, when]) =>
    Object.entries(MARKETS[data.sport] ?? {}).map(([market, title]) => ({ period, market, title: when + " · " + title })),
  ).map(({ period, market, title }) => ({
    title,
    items: [...options.entries()]
      .filter(([, rows]) => rows[0].market === market && rows[0].period === period)
      .sort(
        ([, a], [, b]) =>
          Number(a[0].line) - Number(b[0].line) || a[0].side.localeCompare(b[0].side, "en"),
      ),
  }));
  return (
    <section className={s.detail} aria-label="Match detail">
      <header>
        <div>
          <h2>{teams(focus)}</h2>
          <p>
            <LeagueLabel m={focus} /> · {day(focus.kickoff)} {hm(focus.kickoff)} ·{" "}
            {started ? "started" : "in " + span(focus.kickoff - now)}
          </p>
        </div>
        {close && (
          <button type="button" className={s.link} onClick={close}>
            Close
          </button>
        )}
      </header>
      <label className={s.choose}>
        <span>Selection</span>
        <select
          value={sel}
          onChange={(e) => {
            const next = options.get(e.target.value);
            if (next) choose([...next].sort((a, b) => Number(b.drop) - Number(a.drop))[0]);
          }}
        >
          {groups.map(
            (g) =>
              g.items.length > 0 && (
                <optgroup key={g.title} label={g.title}>
                  {g.items.map(([id, rows]) => {
                    const books = new Set(rows.map((m) => m.book)).size;
                    const best = Math.max(...rows.map((m) => Number(m.drop)));
                    return (
                      <option key={id} value={id}>
                        {selectionLabel(rows[0])} · {books} {books === 1 ? "book" : "books"}
                        {best > 0 ? " · biggest drop " + best.toFixed(1) + "%" : ""}
                      </option>
                    );
                  })}
                </optgroup>
              ),
          )}
        </select>
      </label>
      <h3>
        <Pick m={head} />
        {side && <small>{side}</small>}
      </h3>
      <BookChart
        key={sel}
        series={series.filter((x) => !off.has(x.book))}
        kickoff={focus.kickoff}
        hot={hot}
        focus={
          focus.kind === "price"
            ? { book: focus.book, t: Math.round(focus.received * 1000), price: Number(focus.new) }
            : null
        }
      />
      <table className={s.books}>
        <thead>
          <tr>
            <th>Book</th>
            <th>First</th>
            <th>Low</th>
            <th>{started ? "Last" : "Now"}</th>
            <th>Change</th>
            <th>Last move</th>
          </tr>
        </thead>
        <tbody>
          {series.map((x) => {
            const first = x.points[0];
            const last = x.points.at(-1);
            if (!first || !last) return null;
            const net = (100 * (last.price - first.price)) / first.price;
            const recent = own.filter((m) => m.book === x.book).sort((a, b) => b.quoted - a.quoted)[0];
            return (
              <tr
                key={x.book}
                data-hot={hot === x.book}
                data-off={off.has(x.book)}
                onPointerEnter={() => setHot(x.book)}
                onPointerLeave={() => setHot("")}
              >
                <th scope="row">
                  <label title="Show or hide this book on the chart">
                    <input
                      type="checkbox"
                      checked={!off.has(x.book)}
                      onChange={() => {
                        const next = new Set(off);
                        if (!next.delete(x.book)) next.add(x.book);
                        setOff(next);
                      }}
                    />
                    <i style={{ background: x.color }} />
                    {x.name}
                  </label>
                </th>
                <td>{odds(first.price)}</td>
                <td>{odds(Math.min(...x.points.map((p) => p.price)))}</td>
                <td>
                  <b>{odds(last.price)}</b>
                </td>
                <td data-dir={net < -0.005 ? "down" : net > 0.005 ? "up" : ""}>
                  {(net < 0 ? "−" : "+") + Math.abs(net).toFixed(1)}%
                </td>
                <td>{recent ? hms(recent.quoted) : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {quiet.length > 0 && (
        <p className={s.fine}>No change recorded at {quiet.map(bookName).join(", ")} on this selection.</p>
      )}
      {order.length > 0 && (
        <div className={s.order}>
          <h4>Who moved first</h4>
          <ol>
            {order.map((x, i) => (
              <li key={x.book}>
                <span>{i + 1}</span>
                <i style={{ background: bookColor(x.book) }} />
                <b>{bookName(x.book)}</b>
                <time>{i ? "+" + span(x.after) : hms(x.move.quoted)}</time>
                <Odds m={x.move} />
              </li>
            ))}
          </ol>
          <p className={s.fine}>
            {order.length === 1
              ? "No other book has followed this move."
              : "Ordered by the time each book changed its odds. Under a minute apart is too close to call."}
          </p>
        </div>
      )}
      {focus.uk && (
        <p className={s.fine}>
          UK after the move: {focus.uk.book} {odds(focus.uk.price)} at {hms(focus.uk.at)}.
        </p>
      )}
      <div className={s.log}>
        <div className={s.logHead}>
          <h4>{whole ? "Every move in this match" : "Every move on this selection"}</h4>
          <div className={s.seg} role="group" aria-label="Moves shown">
            <button type="button" aria-pressed={!whole} onClick={() => setWhole(false)}>
              Selection
            </button>
            <button type="button" aria-pressed={whole} onClick={() => setWhole(true)}>
              Whole match
            </button>
          </div>
        </div>
        <ul>
          {list.slice(0, all ? undefined : 40).map((m) => (
            <li key={keyOf(m)} data-active={keyOf(m) === keyOf(focus)}>
              <button type="button" onClick={() => choose(m)}>
                <time title={"We recorded it at " + hms(m.received)}>{hms(m.quoted)}</time>
                <span className={s.chip}>
                  <i style={{ background: bookColor(m.book) }} />
                  {bookName(m.book)}
                </span>
                {whole && <Pick m={m} />}
                <Odds m={m} />
              </button>
            </li>
          ))}
        </ul>
        {!all && list.length > 40 && (
          <button type="button" className={s.link} onClick={() => setAll(true)}>
            Show all {list.length} moves
          </button>
        )}
      </div>
    </section>
  );
}

// Filters survive a switch between Football and Basketball. Per browser tab.
const SAVED = "odds-drop-desk-filters-2";
function saved(): Record<string, unknown> {
  try {
    return JSON.parse(window.sessionStorage.getItem(SAVED) || "{}") ?? {};
  } catch {
    return {};
  }
}

export default function Board({ data }: { data: Snapshot }) {
  const [league, setLeague] = useState("");
  const [book, setBook] = useState("");
  const [market, setMarket] = useState("");
  const [period, setPeriod] = useState("");
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>("review");
  const [sort, setSort] = useState<Order>("newest");
  const [threshold, setThreshold] = useState(String(data.threshold));
  const [minBooks, setMinBooks] = useState(1);
  const [hideLate, setHideLate] = useState(true);
  const [pullbacks, setPullbacks] = useState(false);
  const [blips, setBlips] = useState(false);
  const [upcoming, setUpcoming] = useState(true);
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [closed, setClosed] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [limit, setLimit] = useState(80);
  const [loaded, setLoaded] = useState(false);
  const [stamp, setStamp] = useState<{ at: number | null; before: number | null }>({
    at: data.health.at,
    before: null,
  });
  // Remember the scan before this one, so rows that arrived since can be marked.
  if (stamp.at !== data.health.at) setStamp({ at: data.health.at, before: stamp.at });
  const now = useNow(data.health.at ?? data.run?.poll ?? 0);
  const narrow = useNarrow();

  useEffect(() => {
    // A one-time restore from browser storage, after mount so the server
    // render and the first client render agree.
    /* eslint-disable react-hooks/set-state-in-effect */
    const f = saved();
    if (typeof f.book === "string") setBook(f.book);
    if (f.period === "" || PERIODS.some(([k]) => k === f.period)) setPeriod(f.period as string);
    if (typeof f.query === "string") setQuery(f.query);
    if (typeof f.threshold === "string") setThreshold(f.threshold);
    if (typeof f.minBooks === "number") setMinBooks(f.minBooks);
    if (typeof f.hideLate === "boolean") setHideLate(f.hideLate);
    if (typeof f.pullbacks === "boolean") setPullbacks(f.pullbacks);
    if (typeof f.blips === "boolean") setBlips(f.blips);
    if (typeof f.upcoming === "boolean") setUpcoming(f.upcoming);
    if (VIEWS.some(([k]) => k === f.view)) setView(f.view as View);
    if (SORTS.some(([k]) => k === f.sort)) setSort(f.sort as Order);
    setLoaded(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);
  useEffect(() => {
    if (!loaded) return;
    try {
      window.sessionStorage.setItem(
        SAVED,
        JSON.stringify({ book, period, query, threshold, minBooks, hideLate, pullbacks, blips, upcoming, view, sort }),
      );
    } catch {
      // Storage can be unavailable. Filters then reset on a sport change.
    }
  }, [loaded, book, period, query, threshold, minBooks, hideLate, pullbacks, blips, upcoming, view, sort]);

  const charts = useMemo(() => chartIndex(data.moves, data.history), [data]);
  const sequences = useMemo(() => sequenceIndex([...(data.leadIn ?? []), ...data.moves]), [data]);
  const h = data.health;
  const slate = data.leagues ?? [];
  const labels = useMemo(() => {
    const names = new Map((data.leagues ?? []).map((l) => [l.league, l.competition]));
    for (const m of data.moves) if (m.league) names.set(m.league, m.competition);
    return new Map(Array.from(names, ([id, raw]) => [id, leagueInfo(data.sport, id, raw)]));
  }, [data]);
  const leagues = Array.from(labels).sort((a, b) => a[1].label.localeCompare(b[1].label, "en"));
  const cutoff = Number(threshold) > 0 ? Number(threshold) : data.threshold;
  const words = query.trim().toLowerCase();
  const entries = useMemo(() => {
    const rows = data.moves.filter(
      (m) =>
        (!upcoming || m.kickoff > now) &&
        (!league || league === m.league) &&
        (!book || book === m.book) &&
        (!market || market === m.market) &&
        (!period || period === m.period) &&
        (!words ||
          (teams(m) + " " + (labels.get(m.league)?.search ?? m.competition)).toLowerCase().includes(words)),
    );
    const books = (m: Move) => new Set((sequences.get(m) ?? [{ move: m }]).map((x) => x.move.book)).size;
    const seen = new Map<string, Tick[]>();
    const skip = (m: Move) => {
      const id = seriesOf(m);
      if (!seen.has(id)) seen.set(id, chartPoints(m, [], charts.get(id)));
      const points = seen.get(id);
      return (
        (!pullbacks && context(m, points)?.kind === "pullback") || (!blips && reversedIn(m, points) != null)
      );
    };
    return feed(rows, {
      view,
      cutoff,
      order: sort,
      minBooks,
      hideLate,
      books,
      skip: pullbacks && blips ? undefined : skip,
    });
  }, [
    data,
    labels,
    sequences,
    charts,
    now,
    upcoming,
    league,
    book,
    market,
    period,
    words,
    view,
    cutoff,
    sort,
    minBooks,
    hideLate,
    pullbacks,
    blips,
  ]);
  // Consensus moves use every book, whatever the Book filter says.
  const steamGroups = useMemo(() => {
    if (view !== "steam") return [];
    const rows = data.moves.filter(
      (m) =>
        (!upcoming || m.kickoff > now) &&
        (!league || league === m.league) &&
        (!market || market === m.market) &&
        (!period || period === m.period) &&
        (!words ||
          (teams(m) + " " + (labels.get(m.league)?.search ?? m.competition)).toLowerCase().includes(words)),
    );
    const found = steams(rows, (m, b) => chartPoints(m, [], charts.get(selection(m) + "/" + b)));
    const byMatch = new Map<string, Steam[]>();
    for (const st of found) {
      const id = fixture(st.first);
      if (!byMatch.has(id)) byMatch.set(id, []);
      byMatch.get(id)!.push(st);
    }
    const strength = (x: Steam) => x.books.length * 100 + x.median;
    const groups = [...byMatch.values()].map((list) =>
      list.sort((x, y) => (sort === "newest" ? y.end - x.end : 0) || strength(y) - strength(x)),
    );
    return groups.sort(
      (x, y) =>
        (sort === "soonest" ? x[0].first.kickoff - y[0].first.kickoff : 0) ||
        (sort === "newest" ? y[0].end - x[0].end : 0) ||
        strength(y[0]) - strength(x[0]),
    );
  }, [data, labels, charts, view, now, upcoming, league, market, period, words, sort]);
  const pickOf = (m: Move): Chosen => ({ fx: fixture(m), sel: selection(m), key: keyOf(m) });
  const choose = (m: Move) => {
    setChosen(pickOf(m));
    setClosed(false);
  };
  // On a wide screen the chart always shows something: the top row by default.
  const kept = chosen && data.moves.some((m) => fixture(m) === chosen.fx) ? chosen : null;
  const top = view === "steam" ? steamGroups[0]?.[0].first : entries[0]?.lead;
  const open = closed ? null : (kept ?? (!narrow && top ? pickOf(top) : null));
  const sortNote = SORTS.find(([k]) => k === sort)?.[2];
  const detail = open && (
    <Detail
      key={open.fx}
      data={data}
      charts={charts}
      sequences={sequences}
      chosen={open}
      now={now}
      choose={choose}
      close={narrow ? () => setClosed(true) : undefined}
    />
  );

  const row = (e: Entry) => {
    const m = e.lead;
    const isOpen = expanded.has(e.id);
    const others = e.moves.filter((x) => x !== m);
    const points = m.kind === "price" ? chartPoints(m, [], charts.get(seriesOf(m))) : [];
    const state = nowOf(m, points);
    const kind = context(m, points)?.kind;
    const undone = m.kind === "price" ? reversedIn(m, points) : null;
    const apart =
      m.kind === "price" && Number(m.drop) > 0
        ? outOfLine(
            m,
            Object.keys(BOOKS)
              .filter((b) => b !== m.book)
              .map((b) => chartPoints(m, [], charts.get(selection(m) + "/" + b))),
          )
        : null;
    const onDay = state && points[0] ? (100 * (state.price - points[0].price)) / points[0].price : null;
    const started = now >= m.kickoff;
    const left = m.kickoff - now;
    const order = bookOrder(sequences.get(m));
    // Name the other headline only when it says something the row does not.
    const other =
      sort !== "newest" ? e.latest : Number(e.biggest.drop) >= Number(m.drop) + 2 ? e.biggest : m;
    const active = open?.fx === e.id;
    return (
      <li
        key={e.id}
        className={s.row}
        data-active={active}
        data-new={stamp.before != null && m.received > stamp.before}
      >
        <button type="button" className={s.main} onClick={() => choose(m)} aria-pressed={active}>
          <span className={s.kickoff}>
            <b>{kickoffText(m.kickoff, now)}</b>
            <small data-soon={!started && left < 900}>{started ? "started" : "in " + span(left)}</small>
          </span>
          <span className={s.match}>
            <b>{teams(m)}</b>
            <LeagueLabel m={m} />
          </span>
          <span className={s.move}>
            <Pick m={m} />
            <span>
              <Odds m={m} />
              {undone != null ? (
                <i className={s.blip} title="The same book put the odds back within minutes: an error or an overreaction">
                  undone in {span(undone)}
                </i>
              ) : (
                kind === "low" && <i className={s.low}>new low</i>
              )}
              {apart != null && (
                <i className={s.back} title="How far below the lowest of the other books the odds were at that moment">
                  {apart}% below other books
                </i>
              )}
              {kind === "pullback" && (
                <i className={s.back} title="A step down, but the odds are still above where they stood an hour before">
                  pullback
                </i>
              )}
            </span>
          </span>
          <span className={s.who}>
            <span className={s.when}>
              <Age seconds={now - m.quoted} />
              <small title={"We recorded it at " + hms(m.received)}>
                at {hms(m.quoted)}
                {lateMove(m) && <em> · last 5 min</em>}
              </small>
            </span>
            <span className={s.chain}>
              {order.length ? (
                order
                  .slice(0, 3)
                  .map((x) => <BookChip key={x.book} book={x.book} after={x.after} solo={order.length === 1} />)
              ) : (
                <BookChip book={m.book} />
              )}
              {order.length > 3 && <small>+{order.length - 3} more</small>}
            </span>
          </span>
          <span className={s.state}>
            {points.length > 1 && <Spark points={points} at={m.received} />}
            {state && (
              <small data-state={state.state}>
                {started ? "Last" : "Now"} <b>{odds(state.price)}</b> {STATE[state.state]}
                {onDay != null && (
                  <span title="Change since the first odds we recorded for this book, up to 24 hours back">
                    {" "}
                    · day {(onDay < 0 ? "−" : "+") + Math.abs(onDay).toFixed(1)}%
                  </span>
                )}
              </small>
            )}
          </span>
        </button>
        {others.length > 0 && (
          <button
            type="button"
            className={s.more}
            aria-expanded={isOpen}
            title={isOpen ? "Hide the other moves" : "Show the other moves in this match"}
            onClick={() => {
              const next = new Set(expanded);
              if (isOpen) next.delete(e.id);
              else next.add(e.id);
              setExpanded(next);
            }}
          >
            {isOpen ? "▴ Hide" : "▾ " + others.length}
          </button>
        )}
        {other !== m && (
          <button type="button" className={s.also} onClick={() => choose(other)}>
            {sort === "newest" ? "Biggest in 24h" : "Latest"}: <Pick m={other} /> <Odds m={other} /> at{" "}
            {day(other.quoted) === day(now) ? hms(other.quoted) : kickoffText(other.quoted, now)}
          </button>
        )}
        {isOpen && (
          <ul className={s.sub}>
            {others.slice(0, 60).map((x) => (
              <li key={keyOf(x)} data-active={open?.key === keyOf(x)}>
                <button type="button" onClick={() => choose(x)}>
                  <time>{hms(x.quoted)}</time>
                  <BookChip book={x.book} />
                  <Pick m={x} />
                  <Odds m={x} />
                </button>
              </li>
            ))}
            {others.length > 60 && (
              <li className={s.fine}>
                {others.length - 60} more in the match list on the chart side, under Whole match.
              </li>
            )}
          </ul>
        )}
        {narrow && active && detail}
      </li>
    );
  };

  const steamRow = (group: Steam[]) => {
    const st = group[0];
    const m = st.first;
    const id = fixture(m);
    const isOpen = expanded.has(id);
    const started = now >= m.kickoff;
    const left = m.kickoff - now;
    const mid = (xs: number[]) => {
      const v = [...xs].sort((x, y) => x - y);
      return v.length % 2 ? v[v.length >> 1] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
    };
    const before = mid(st.books.map((b) => b.before));
    const after = mid(st.books.map((b) => b.after));
    const latest = st.books
      .map((b) => chartPoints(m, [], charts.get(selection(m) + "/" + b.book)).at(-1)?.price)
      .filter((p): p is number => p != null);
    const nowPrice = latest.length ? mid(latest) : null;
    const state =
      nowPrice == null
        ? null
        : nowPrice < after - 0.0005
          ? "shorter"
          : nowPrice <= after + 0.005
            ? "held"
            : nowPrice >= before - 0.0005
              ? "reversed"
              : "drifted";
    const took = Math.max(0, st.end / 1000 - st.books[0].first.received);
    const active = open?.fx === id;
    return (
      <li key={st.id} className={s.row} data-active={active}>
        <button type="button" className={s.main} onClick={() => choose(m)} aria-pressed={active}>
          <span className={s.kickoff}>
            <b>{kickoffText(m.kickoff, now)}</b>
            <small data-soon={!started && left < 900}>{started ? "started" : "in " + span(left)}</small>
          </span>
          <span className={s.match}>
            <b>{teams(m)}</b>
            <LeagueLabel m={m} />
          </span>
          <span className={s.move}>
            <Pick m={m} />
            <span>
              <span className={s.price} title="Median of the books that moved">
                {odds(before)} <em>→</em> <b>{odds(after)}</b>
                <i data-dir="down">−{st.median.toFixed(1)}%</i>
              </span>
              <i className={s.low}>{st.books.length} books</i>
            </span>
          </span>
          <span className={s.who}>
            <span className={s.when}>
              <Age seconds={now - m.quoted} />
              <small title={"First book moved at " + hms(m.quoted)}>
                at {hms(m.quoted)} · over {span(took)}
              </small>
            </span>
            <span className={s.chain}>
              {st.books.slice(0, 3).map((b) => (
                <BookChip key={b.book} book={b.book} after={Math.round(b.first.quoted - m.quoted)} />
              ))}
              {st.books.length > 3 && <small>+{st.books.length - 3} more</small>}
            </span>
          </span>
          <span className={s.state}>
            {state && nowPrice != null && (
              <small data-state={state}>
                {started ? "Last" : "Now"} <b>{odds(nowPrice)}</b> {STATE[state]}
              </small>
            )}
          </span>
        </button>
        {group.length > 1 && (
          <button
            type="button"
            className={s.more}
            aria-expanded={isOpen}
            title={isOpen ? "Hide the other consensus moves" : "Show the other consensus moves in this match"}
            onClick={() => {
              const next = new Set(expanded);
              if (isOpen) next.delete(id);
              else next.add(id);
              setExpanded(next);
            }}
          >
            {isOpen ? "▴ Hide" : "▾ " + (group.length - 1)}
          </button>
        )}
        {isOpen && (
          <ul className={s.sub}>
            {group.slice(1).map((x) => (
              <li key={x.id} data-active={open?.sel === x.sel}>
                <button type="button" onClick={() => choose(x.first)}>
                  <time>{hms(x.first.quoted)}</time>
                  <span className={s.chip}>{x.books.length} books</span>
                  <Pick m={x.first} />
                  <span className={s.price}>
                    <i data-dir="down">−{x.median.toFixed(1)}%</i>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {narrow && active && detail}
      </li>
    );
  };
  const count = view === "steam" ? steamGroups.length : entries.length;

  return (
    <>
      <div className={s.bar}>
        <div className={s.seg} role="group" aria-label="Show">
          {VIEWS.map(([k, label]) => (
            <button type="button" key={k} aria-pressed={view === k} onClick={() => setView(k)}>
              {k === "review" ? label + " ≥ " + cutoff + "%" : label}
            </button>
          ))}
        </div>
        <div className={s.seg} role="group" aria-label="Sort">
          {SORTS.map(([k, label]) => (
            <button type="button" key={k} aria-pressed={sort === k} onClick={() => setSort(k)}>
              {label}
            </button>
          ))}
        </div>
        <div className={s.seg} role="group" aria-label="Matches">
          <button type="button" aria-pressed={upcoming} onClick={() => setUpcoming(true)}>
            Upcoming
          </button>
          <button type="button" aria-pressed={!upcoming} onClick={() => setUpcoming(false)}>
            All 24h
          </button>
        </div>
      </div>
      <div className={s.filters}>
        <input
          type="search"
          aria-label="Search"
          placeholder="Team, league or country"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select aria-label="League" value={league} onChange={(e) => setLeague(e.target.value)}>
          <option value="">All leagues</option>
          {leagues.map(([id, info]) => (
            <option key={id} value={id}>
              {info.label}
            </option>
          ))}
        </select>
        <select aria-label="Book" value={book} onChange={(e) => setBook(e.target.value)}>
          <option value="">All books</option>
          {Object.entries(BOOKS).map(([k, v]) => (
            <option key={k} value={k}>
              {v.name}
            </option>
          ))}
        </select>
        <select aria-label="Market" value={market} onChange={(e) => setMarket(e.target.value)}>
          <option value="">All markets</option>
          {Object.entries(MARKETS[data.sport] ?? {}).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <select aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value)}>
          <option value="">Full and half time</option>
          {PERIODS.map(([k, v]) => (
            <option key={k} value={k}>
              {v} only
            </option>
          ))}
        </select>
        <label className={s.num}>
          Min drop
          <input
            type="number"
            min="0.1"
            max="100"
            step="0.5"
            value={threshold}
            onChange={(e) => setThreshold(e.target.value)}
          />
          %
        </label>
        <div className={s.seg} role="group" aria-label="Books that moved">
          {[1, 2, 3].map((n) => (
            <button type="button" key={n} aria-pressed={minBooks === n} onClick={() => setMinBooks(n)}>
              {n === 1 ? "Any book" : n + "+ books"}
            </button>
          ))}
        </div>
        <label className={s.check}>
          <input type="checkbox" checked={hideLate} onChange={() => setHideLate(!hideLate)} />
          Skip last 5 min
        </label>
        <label className={s.check} title="A pullback is a step down while the odds are still above where they stood an hour before">
          <input type="checkbox" checked={pullbacks} onChange={() => setPullbacks(!pullbacks)} />
          Show pullbacks
        </label>
        <label className={s.check} title="A drop the same book undid within ten minutes">
          <input type="checkbox" checked={blips} onChange={() => setBlips(!blips)} />
          Show undone drops
        </label>
      </div>
      <div className={s.grid}>
        <section className={s.feed} aria-label="Matches">
          {view !== "steam" && <LeadStrip leaders={data.leaders} open={() => setView("steam")} />}
          <p className={s.count}>
            <strong>
              {count} {count === 1 ? "match" : "matches"}
            </strong>{" "}
            · {sortNote} · times are when the odds moved, UK time
            {view === "steam" &&
              ` · ${STEAM.minBooks}+ books each ${STEAM.minEach}% shorter or more within ${STEAM.window / 60000} minutes`}
          </p>
          {view === "steam" && (
            <WhoLeads
              leaders={data.leaders}
              fallback={() =>
                tallyOf(
                  steams(data.moves, (m, b) => chartPoints(m, [], charts.get(selection(m) + "/" + b))).filter(
                    (w) => w.end / 1000 >= now - 86400,
                  ),
                )
              }
            />
          )}
          {h.chart_failed_day ? (
            <p className={s.alarm} role="alert">
              {h.chart_failed_day} of {h.chart_checked_day} moves in the last 24h do not match their chart
              record. Treat the charts with care until this is cleared.
            </p>
          ) : null}
          {count ? (
            <ol>
              {view === "steam" ? steamGroups.slice(0, limit).map(steamRow) : entries.slice(0, limit).map(row)}
              {count > limit && (
                <li>
                  <button type="button" className={s.link} onClick={() => setLimit(limit + 80)}>
                    Show {Math.min(80, count - limit)} more matches
                  </button>
                </li>
              )}
            </ol>
          ) : (
            <p className={s.empty}>
              No {view === "shift" ? "line moves" : view === "steam" ? "consensus moves" : "moves"} match these
              filters.
              {upcoming && " Started matches are under All 24h."}
              {view === "review" && " Lower the minimum drop to see smaller moves."}
            </p>
          )}
        </section>
        {!narrow && <aside className={s.side}>{detail || <p className={s.empty}>Pick a match to see its chart.</p>}</aside>}
      </div>
      <details className={s.feedInfo}>
        <summary>Feed details</summary>
        <p>
          Pre-match odds only, full time and half time. Last odds received{" "}
          {h.at ? hms(h.at) : "never"}. {h.priced ?? "—"} of {h.scheduled ?? h.fixtures} fixtures have odds
          {slate.length > 0 && <>, in {slate.filter((l) => l.priced > 0).length} of {slate.length} leagues</>}.{" "}
          {h.missing || 0} failed and {h.unpolled || 0} were not checked in the last scan.
          {h.total && h.flagged != null ? (
            <>
              {" "}
              The provider marks {((100 * h.flagged) / h.total).toFixed(1)}% of odds as stale.
              {h.retained != null && <> {h.retained} unchanged odds are kept as the base for later moves.</>}
              {h.invalid_clock ? <> {h.invalid_clock} odds had an invalid time.</> : null}
            </>
          ) : null}
          {h.chart_checked_day != null && (
            <>
              {" "}
              Chart check: {h.chart_failed_day || 0} of {h.chart_checked_day} moves in the last 24h failed to match
              their chart record.
            </>
          )}
        </p>
      </details>
    </>
  );
}
