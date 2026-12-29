"use client";

import Image from "next/image";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import BookChart, { type ChartSeries } from "./BookChart";
import { BOOKS, bookColor, bookName, day, hm, hms, kickoffText, odds, span } from "./books";
import s from "./desk.module.css";
import { leagueInfo } from "./leagues";
import PaperRecord from "./PaperRecord";
import { Age, SparkLine, SportNav, useNarrow } from "./parts";
import {
  afterSignal,
  bookOrder,
  chartIndex,
  chartPoints,
  checkAt,
  fixture,
  handicap,
  keyOf,
  lateMove,
  marketTag,
  selection,
  selectionLabel,
  sequenceIndex,
  seriesOf,
  STEAM,
  type Base,
  type Judged,
  type Leaders,
  type LeaderPeriod,
  type SplitKey,
  type Entry,
  type Move,
  type Order,
  type View,
} from "./moves";
import { unpackRuns } from "./pack";
import { API, listQuery } from "./query";
import type { BetRow, Call, DeskList, DeskRow, MatchData, Run, Scope } from "./rows";
import {
  betsOf,
  callFor,
  callsOf,
  entriesOf,
  shownCall,
  steamsOf,
  unpack,
  type CallName,
  type Desk as DeskData,
  type SteamItem,
} from "./view";

const teams = (m: { home: string; away: string }) => m.home + " v " + m.away;
const percent = (m: Base) => {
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

function PollStatus({
  run,
  missing,
  refresh: ask,
  problem,
  loading,
}: {
  run?: Run | null;
  missing: boolean;
  refresh: () => Promise<void>;
  problem: string;
  loading: boolean;
}) {
  const [pending, setPending] = useState(false);
  const [now, setNow] = useState(0);
  const [checked, setChecked] = useState<{ at: number } | null>(null);
  const cooldown = useRef(0);
  const next = useRef(0);
  const due = run?.due;
  const poll = run?.poll;
  const refresh = useCallback(() => {
    const t = Date.now() / 1000;
    if (pending || t < cooldown.current) return;
    cooldown.current = t + 60;
    next.current = Math.max(t + 60, checkAt(t, due));
    setChecked({ at: t });
    setNow(t);
    setPending(true);
    void ask().finally(() => setPending(false));
  }, [ask, pending, due]);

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
  const warning = problem
    ? problem
    : !run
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
    <div className={s.status} data-state={warning && !loading ? "warn" : "ok"}>
      <span className={s.dot} aria-hidden="true" />
      <span role="status">
        <strong>{loading ? "Loading" : warning || "Live"}</strong>
        {run && <> · last scan {hms(run.poll)}</>}
        {run && late && now > 0 && <> ({span(now - run.poll)} ago)</>}
        {due && !late && <> · next about {hm(due)}</>}
      </span>
      <button
        type="button"
        disabled={pending || loading || wait > 0}
        onClick={refresh}
        title="Check for a newer scan now. The desk also checks by itself."
      >
        {pending ? "Checking…" : wait ? "Refresh in " + wait + "s" : "Refresh"}
      </button>
    </div>
  );
}

function LeagueLabel({ m }: { m: { sport: string; league: string; competition: string } }) {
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
              {" "}
              · ROI when leading <b data-dir={tone(top.when_led.roi)}>{signed(top.when_led.roi)}</b>{" "}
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

function WhoLeads({ leaders, fallback }: { leaders?: Leaders; fallback?: LeaderPeriod }) {
  const [period, setPeriod] = useState<"day" | "week" | "all">("day");
  const [split, setSplit] = useState<SplitKey>("market");
  const shown = leaders ? leaders.periods[period] : period === "day" ? fallback : null;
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
            Beat close, CLV, Won and ROI are for the moves each book led. Small numbers show how many moves each figure
            rests on: treat anything under about 100 as noise.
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
function BookChip({ book, after, solo }: { book: string; after?: number; solo?: boolean }) {
  return (
    <span className={s.chip} title={bookName(book)}>
      <i style={{ background: bookColor(book) }} />
      {BOOKS[book]?.short ?? book}
      {after ? <small>+{span(after)}</small> : solo ? <small>only</small> : null}
    </span>
  );
}

function Odds({ m }: { m: Base }) {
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

function Pick({ m }: { m: Base }) {
  return (
    <span className={s.pick}>
      <i data-half={m.period === "half_time" || undefined}>{marketTag(m.sport, m.market, m.period)}</i>
      {m.kind === "shift" ? "Main line" : selectionLabel(m)}
    </span>
  );
}

// A small picture of where this book's odds went around the move.
function Spark({ runs, at }: { runs: number[] | undefined; at: number }) {
  if (!runs) return null;
  const points = chartPoints({} as Move, [], unpackRuns(runs));
  const from = Math.max(points[0]?.t ?? 0, at * 1000 - 2 * 3600000);
  return <SparkLine points={points.filter((p) => p.t >= from)} />;
}

const CALLS: CallName[] = ["Bet", "Watch", "Skip"];
const edgeText = (edge = 0) => (edge < 0 ? "−" : "+") + Math.abs(edge).toFixed(1) + "%";
const noCall = (c: { old?: boolean }) =>
  c.old
    ? "No paper verdict: the odds here are more than 7 minutes old."
    : "No paper verdict: fewer than three books are on this line in the latest scan.";

// Bet, Watch or Skip as one coloured label, the same everywhere.
function CallLabel({ call }: { call: Call | null }) {
  if (!call?.verdict) return null;
  return (
    <strong className={s.label} data-call={call.verdict} title={"Paper, not proven. " + plain(call)}>
      {call.verdict} {call.grade}
    </strong>
  );
}

// The numbers and the reason behind it, under the row.
function CallLine({ call, open }: { call: Call & { old?: boolean }; open: () => void }) {
  if (!call.verdict)
    return (
      <button type="button" className={s.call} onClick={open}>
        <span>{noCall(call)}</span>
      </button>
    );
  return (
    <button type="button" className={s.call} onClick={open} data-call={call.verdict} title={plain(call)}>
      <span className={s.numbers}>
        <CallLabel call={call} />
        <span>
          Best <b>{odds(call.bestOdds!)}</b> {bookName(call.bestBook!)}
        </span>
        <span>
          Fair <b>{odds(call.fair!)}</b>
        </span>
        <span>
          Minimum <b>{odds(call.minimum!)}</b>
        </span>
        <span>
          Edge <b data-edge={call.verdict}>{edgeText(call.edge)}</b>
        </span>
        {call.verdict !== "Skip" && <span className={s.why}>{plain(call)}</span>}
      </span>
    </button>
  );
}
// The rule names a book by its feed id.
const plain = (call: Call) =>
  call.reason!.startsWith(call.bestBook + " ")
    ? bookName(call.bestBook!) + call.reason!.slice(call.bestBook!.length)
    : call.reason!;

// The same verdict in the match panel, with the reason and the books behind it.
function CallCard({ call }: { call: Call & { old?: boolean } }) {
  const used = call.board?.split(" ") ?? [];
  const missing = Object.keys(BOOKS).filter((b) => !used.includes(b));
  return (
    <section className={s.card} aria-label="Paper verdict">
      <header>
        <CallLabel call={call} />
        <span className={s.paper}>Paper, not proven</span>
      </header>
      <p>{call.verdict ? plain(call) : noCall(call)}</p>
      {call.verdict && (
        <>
          <dl>
            <div>
              <dt>Best odds</dt>
              <dd>
                {odds(call.bestOdds!)} <small>{bookName(call.bestBook!)}</small>
              </dd>
            </div>
            <div>
              <dt>Fair odds</dt>
              <dd>{odds(call.fair!)}</dd>
            </div>
            <div>
              <dt>Minimum to take</dt>
              <dd>{odds(call.minimum!)}</dd>
            </div>
            <div>
              <dt>Edge</dt>
              <dd>{edgeText(call.edge)}</dd>
            </div>
          </dl>
          <p className={s.fine}>
            From {used.map(bookName).join(", ")}, on this line now.
            {missing.length > 0 &&
              ` Left out: ${missing.map(bookName).join(", ")}. A book counts only if the match's latest scan had it on this line, on every side. One that has not changed its odds in 24 hours is not in the desk's file.`}
          </p>
        </>
      )}
    </section>
  );
}

// What each book did once the signal was in: its odds then, now, and how far
// they went in between.
function After({
  after,
  signal,
  started,
  show,
}: {
  after: NonNullable<ReturnType<typeof afterSignal>>;
  signal: Move;
  started: boolean;
  show: () => void;
}) {
  return (
    <div className={s.after}>
      <h4>
        After the signal
        <small>
          since {hms(signal.quoted)}, last read {hms(after.until / 1000)}
        </small>
      </h4>
      <table className={s.books}>
        <thead>
          <tr>
            <th>Book</th>
            <th>At signal</th>
            <th>{started ? "Last" : "Now"}</th>
            <th>Change</th>
            <th>Range since</th>
            <th>Moves</th>
          </tr>
        </thead>
        <tbody>
          {after.books.map((x) => {
            const net = x.then == null ? null : (100 * (x.now - x.then)) / x.then;
            return (
              <tr key={x.book}>
                <th scope="row">
                  <BookChip book={x.book} />
                </th>
                <td>{x.then == null ? "—" : odds(x.then)}</td>
                <td>
                  <b>{odds(x.now)}</b>
                </td>
                <td data-dir={net == null ? "" : net < -0.005 ? "down" : net > 0.005 ? "up" : ""}>
                  {net == null
                    ? "—"
                    : Math.abs(net) <= 0.005
                      ? "same"
                      : (net < 0 ? "−" : "+") + Math.abs(net).toFixed(1) + "%"}
                </td>
                <td>{x.low === x.high ? "—" : odds(x.low) + " to " + odds(x.high)}</td>
                <td>{x.moves}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className={s.fine}>
        {after.own
          ? `${after.own} ${after.own === 1 ? "move" : "moves"} on this selection since. `
          : "No book has changed this selection since. "}
        {after.other > 0 ? (
          <button type="button" className={s.link} onClick={show}>
            {after.other} {after.other === 1 ? "move" : "moves"} on the match&apos;s other lines
          </button>
        ) : (
          "Nothing on the match's other lines either."
        )}
      </p>
    </div>
  );
}

type Chosen = { fx: string; sel: string; key: string; name: string };

function Detail({
  data,
  chosen,
  now,
  choose,
  close,
  call,
}: {
  data: MatchData;
  chosen: Chosen;
  now: number;
  choose: (m: Base) => void;
  close?: () => void;
  call: (Call & { old?: boolean }) | null;
}) {
  const charts = useMemo(() => chartIndex(data.moves, data.history), [data]);
  const sequences = useMemo(() => sequenceIndex([...data.leadIn, ...data.moves]), [data]);
  const [hot, setHot] = useState("");
  const [off, setOff] = useState<Set<string>>(new Set());
  const [scope, setScope] = useState<"selection" | "match" | "after">("selection");
  const [all, setAll] = useState(false);
  const match = data.moves;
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
  const after = selection(focus) === sel ? afterSignal(focus, series, match) : null;
  // A line move has nothing "after": the list falls back to the selection.
  const listed = scope === "after" && !after ? "selection" : scope;
  const whole = listed !== "selection";
  const list = (listed === "after" ? after!.list : whole ? match : own.concat(match.filter((m) => m.kind === "shift" && m.market === head.market)))
    .slice()
    .sort((a, b) => b.quoted - a.quoted || b.received - a.received);
  const started = now >= focus.kickoff;
  const groups = PERIODS.flatMap(([period, when]) =>
    Object.entries(MARKETS[data.sport] ?? {}).map(([market, title]) => ({
      period,
      market,
      title: when + " · " + title,
    })),
  ).map(({ period, market, title }) => ({
    title,
    items: [...options.entries()]
      .filter(([, rows]) => rows[0].market === market && rows[0].period === period)
      .sort(([, a], [, b]) => Number(a[0].line) - Number(b[0].line) || a[0].side.localeCompare(b[0].side, "en")),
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
      {call && <CallCard call={call} />}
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
      {after && (
        <After after={after} signal={focus} started={started} show={() => setScope("after")} />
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
          <h4>
            {listed === "after"
              ? "Every move in this match since the signal"
              : whole
                ? "Every move in this match"
                : "Every move on this selection"}
          </h4>
          <div className={s.seg} role="group" aria-label="Moves shown">
            <button type="button" aria-pressed={!whole} onClick={() => setScope("selection")}>
              Selection
            </button>
            <button type="button" aria-pressed={listed === "match"} onClick={() => setScope("match")}>
              Whole match
            </button>
            {after && (
              <button type="button" aria-pressed={listed === "after"} onClick={() => setScope("after")}>
                After signal
              </button>
            )}
          </div>
        </div>
        {list.length === 0 && <p className={s.fine}>Nothing has moved since.</p>}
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

// Null means there is nothing new, or the match is no longer on file.
async function ask<T>(query: string): Promise<T | null> {
  let answer: Response;
  try {
    // The route marks every answer as not to be stored.
    answer = await fetch(API + query);
  } catch {
    throw Error("No connection");
  }
  if (answer.status === 204 || answer.status === 410) return null;
  if (answer.status === 404) throw Error("Log in again to see new odds");
  if (!answer.ok) throw Error("Could not load new odds");
  return answer.json();
}

// The page: header, status and board. The list is asked for on opening and
// after each scan. Graphs are asked for one match at a time.
export default function Desk({ sport }: { sport: string }) {
  const [list, setList] = useState<DeskList | null>(null);
  const [problem, setProblem] = useState("");
  const held = useRef<DeskList | null>(null);
  const wanted = useRef<Scope>("upcoming");
  const load = useCallback(async () => {
    const scope = wanted.current;
    const old = held.current;
    try {
      const have = old?.scope === scope ? "&have=" + old.scan : "";
      const next = await ask<DeskList>(listQuery(sport, scope) + have);
      // The short list must not replace the full one after a switch to All 24h.
      if (next && (scope === "all" || wanted.current === scope)) {
        held.current = next;
        setList(next);
      }
      setProblem("");
    } catch (error) {
      setProblem((error as Error).message);
    }
  }, [sport]);
  const want = useCallback(
    (scope: Scope) => {
      wanted.current = scope;
      if (scope === "all" && held.current?.scope !== "all") void load();
    },
    [load],
  );
  useEffect(() => void load(), [load]);
  const data = useMemo(() => list && unpack(list), [list]);
  const loading = !list && !problem;
  return (
    <main className={s.desk}>
      <header className={s.top}>
        <h1>Odds Drop Desk</h1>
        <SportNav now={sport} />
        <PollStatus
          run={list?.run}
          missing={Boolean(list?.health.missing || list?.health.unpolled)}
          refresh={load}
          problem={problem}
          loading={loading}
        />
      </header>
      {data ? (
        <Board data={data} want={want} problem={problem} />
      ) : (
        <p className={s.empty} role="status">
          {loading ? "Loading the odds…" : "No odds data available. " + problem + "."}
        </p>
      )}
    </main>
  );
}

// The graph and moves of one match, asked for when it is opened and again
// after each new scan while it stays open.
function useMatch(sport: string, fx: string | undefined, scan: number) {
  const [held, setHeld] = useState<Record<string, MatchData>>({});
  const [failed, setFailed] = useState<{ fx: string; scan: number; text: string } | null>(null);
  const data = fx ? held[fx] : undefined;
  const have = data?.scan ?? -1;
  const failure = failed && failed.fx === fx && failed.scan === scan ? failed.text : "";
  useEffect(() => {
    if (!fx || have >= scan || failure) return;
    let live = true;
    ask<MatchData>("?sport=" + sport + "&fx=" + encodeURIComponent(fx) + "&scan=" + scan).then(
      (next) => {
        if (!live) return;
        if (next)
          setHeld((old) =>
            Object.fromEntries([
              ...Object.entries(old)
                .filter(([k]) => k !== fx)
                .slice(-9),
              [fx, next],
            ]),
          );
        else setFailed({ fx, scan, text: "This match has no moves left in the last 24 hours." });
      },
      (error: Error) => live && setFailed({ fx, scan, text: error.message }),
    );
    return () => {
      live = false;
    };
  }, [sport, fx, scan, have, failure]);
  return { data, failure, retry: () => setFailed(null) };
}

function Board({ data, want, problem }: { data: DeskData; want: (scope: Scope) => void; problem: string }) {
  const [league, setLeague] = useState("");
  const [book, setBook] = useState("");
  const [market, setMarket] = useState("");
  const [period, setPeriod] = useState("");
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>("review");
  // Set by a click on the verdict counts: only those rows, one per move.
  const [only, setOnly] = useState<CallName | "bets" | null>(null);
  // The lab's settled record of every paper Bet. Loaded only when opened.
  const [record, setRecord] = useState(false);
  const [sort, setSort] = useState<Order>("newest");
  const [threshold, setThreshold] = useState(String(data.threshold));
  const [minBooks, setMinBooks] = useState(1);
  const [hideLate, setHideLate] = useState(true);
  const [pullbacks, setPullbacks] = useState(false);
  const [blips, setBlips] = useState(false);
  const [upcoming, setUpcoming] = useState(true);
  const [chosen, setChosen] = useState<Chosen | null>(null);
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

  useEffect(() => want(upcoming ? "upcoming" : "all"), [want, upcoming]);

  const h = data.health;
  const { labels } = data;
  const leagues = Array.from(labels).sort((a, b) => a[1].label.localeCompare(b[1].label, "en"));
  const cutoff = Number(threshold) > 0 ? Number(threshold) : data.threshold;
  // The last kick-off that has passed. The list only changes when this does.
  const passed = useMemo(() => [...new Set(data.rows.map((m) => m.kickoff))], [data])
    .filter((t) => t <= now)
    .reduce((a, b) => Math.max(a, b), 0);
  const filters = useMemo(
    () => ({ view, sort, league, book, market, period, query, cutoff, minBooks, hideLate, pullbacks, blips, upcoming }),
    [view, sort, league, book, market, period, query, cutoff, minBooks, hideLate, pullbacks, blips, upcoming],
  );
  const entries = useMemo(
    () => (view === "steam" ? [] : entriesOf(data, filters, passed)),
    [data, filters, passed, view],
  );
  const steamGroups = useMemo(
    () => (view === "steam" ? steamsOf(data, filters, passed) : []),
    [data, filters, passed, view],
  );
  const choose = (m: Base) => setChosen({ fx: fixture(m), sel: selection(m), key: keyOf(m), name: teams(m) });
  // Nothing opens by itself: a graph is loaded for the match that is clicked.
  const open = chosen;
  const match = useMatch(data.sport, open?.fx, data.scan);
  const called = useMemo(() => (open ? callFor(data, open.sel, open.key) : undefined), [data, open]);
  const seenAt = data.health.at ?? data.scan;
  const calls = callsOf(data, filters, passed, now, seenAt);
  const bets = useMemo(() => betsOf(data, filters, passed), [data, filters, passed]);
  const waiting = !upcoming && data.scope !== "all";
  const sortNote = SORTS.find(([k]) => k === sort)?.[2];
  const close = narrow ? () => setChosen(null) : undefined;
  const detail =
    open &&
    (match.data ? (
      <Detail
        key={open.fx}
        data={match.data}
        chosen={open}
        now={now}
        choose={choose}
        close={close}
        call={called ? shownCall(called, called.kickoff, now, seenAt) : null}
      />
    ) : (
      <section className={s.detail} aria-label="Match detail">
        <header>
          <h2>{open.name}</h2>
          {close && (
            <button type="button" className={s.link} onClick={close}>
              Close
            </button>
          )}
        </header>
        <p className={s.loading} role="status">
          {match.failure || "Loading the graph…"}
          {match.failure && (
            <button type="button" className={s.link} onClick={match.retry}>
              Try again
            </button>
          )}
        </p>
      </section>
    ));

  const row = (e: Entry<DeskRow>) => {
    const m = e.lead;
    const isOpen = expanded.has(e.id);
    const others = e.moves.filter((x) => x !== m);
    const call = shownCall(m, m.kickoff, now, seenAt);
    const { now: state, tag: kind, undone, flicker, below: apart, day: onDay, order = [] } = m;
    const started = now >= m.kickoff;
    const left = m.kickoff - now;
    // Name the other headline only when it says something the row does not.
    const other = sort !== "newest" ? e.latest : Number(e.biggest.drop) >= Number(m.drop) + 2 ? e.biggest : m;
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
            <span className={s.title}>
              <CallLabel call={call} />
              <b>{teams(m)}</b>
            </span>
            <LeagueLabel m={m} />
          </span>
          <span className={s.move}>
            <Pick m={m} />
            <span>
              <Odds m={m} />
              {undone != null ? (
                <i
                  className={s.blip}
                  title="The same book put the odds back within minutes: an error or an overreaction"
                >
                  undone in {span(undone)}
                </i>
              ) : (
                kind === "low" && <i className={s.low}>new low</i>
              )}
              {flicker != null && undone == null && (
                <i
                  className={s.blip}
                  title="This book had the same odds minutes before: its feed jumped up and came back, so this is not a real drop"
                >
                  same odds {span(flicker)} ago
                </i>
              )}
              {apart != null && flicker == null && (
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
                  .map(([b, after]) => <BookChip key={b} book={b} after={after} solo={order.length === 1} />)
              ) : (
                <BookChip book={m.book} />
              )}
              {order.length > 3 && <small>+{order.length - 3} more</small>}
            </span>
          </span>
          <span className={s.state}>
            {m.spark != null && <Spark runs={data.sparks[m.spark]} at={m.received} />}
            {state && (
              <small data-state={state.state}>
                {started ? "Last" : "Now"} <b>{odds(state.price)}</b> {STATE[state.state]}
                {onDay != null && (
                  <span title="Change since the first odds we recorded for this book, up to 24 hours back">
                    {" "}
                    · day {onDay}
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
        {call && <CallLine call={call} open={() => choose(m)} />}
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
                  <CallLabel call={shownCall(x, x.kickoff, now, seenAt)} />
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

  const steamRow = (group: SteamItem[], single = false) => {
    const st = group[0];
    const m = st.first;
    const id = fixture(m);
    const isOpen = expanded.has(id);
    const started = now >= m.kickoff;
    const left = m.kickoff - now;
    const { before, after, now: state, took } = st;
    const call = shownCall(st, m.kickoff, now, seenAt);
    const active = open?.fx === id && (!single || open.sel === selection(m));
    return (
      <li key={st.id} className={s.row} data-active={active}>
        <button type="button" className={s.main} onClick={() => choose(m)} aria-pressed={active}>
          <span className={s.kickoff}>
            <b>{kickoffText(m.kickoff, now)}</b>
            <small data-soon={!started && left < 900}>{started ? "started" : "in " + span(left)}</small>
          </span>
          <span className={s.match}>
            <span className={s.title}>
              <b>{teams(m)}</b>
            </span>
            <LeagueLabel m={m} />
          </span>
          <span className={s.move}>
            <Pick m={m} />
            <span>
              <span className={s.price} title="Median of the books that moved">
                {odds(before)} <em>→</em> <b>{odds(after)}</b>
                <i data-dir="down">−{st.median.toFixed(1)}%</i>
              </span>
              <i className={s.low}>{st.order.length} books</i>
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
              {st.order.slice(0, 3).map(([b, later]) => (
                <BookChip key={b} book={b} after={later} />
              ))}
              {st.order.length > 3 && <small>+{st.order.length - 3} more</small>}
            </span>
          </span>
          <span className={s.state}>
            {m.spark != null && <Spark runs={data.sparks[m.spark]} at={m.received} />}
            {state && (
              <small data-state={state.state}>
                {started ? "Last" : "Now"} <b>{odds(state.price)}</b> {STATE[state.state]}
                {m.day != null && (
                  <span title="Change on the day for the first book that moved, up to 24 hours back">
                    {" "}
                    · day {m.day}
                  </span>
                )}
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
        {call && <CallLine call={call} open={() => choose(m)} />}
        {isOpen && (
          <ul className={s.sub}>
            {group.slice(1).map((x) => (
              <li key={x.id} data-active={open?.sel === selection(x.first)}>
                <button type="button" onClick={() => choose(x.first)}>
                  <time>{hms(x.first.quoted)}</time>
                  <span className={s.chip}>{x.order.length} books</span>
                  <Pick m={x.first} />
                  <span className={s.price}>
                    <i data-dir="down">−{x.median.toFixed(1)}%</i>
                  </span>
                  <CallLabel call={shownCall(x, x.first.kickoff, now, seenAt)} />
                </button>
              </li>
            ))}
          </ul>
        )}
        {narrow && active && detail}
      </li>
    );
  };
  // One Bet of the last 24 hours: what was on offer, and what became of it.
  const betRow = (b: BetRow) => {
    const started = now >= b.kickoff;
    const active = open?.fx === fixture(b) && open.sel === selection(b);
    return (
      <li key={keyOf(b) + b.taken} className={s.row} data-active={active}>
        <button type="button" className={s.main} onClick={() => choose(b)} aria-pressed={active}>
          <span className={s.kickoff}>
            <b>{kickoffText(b.kickoff, now)}</b>
            <small>{started ? "started" : "in " + span(b.kickoff - now)}</small>
          </span>
          <span className={s.match}>
            <span className={s.title}>
              <CallLabel call={b} />
              <b>{teams(b)}</b>
            </span>
            <LeagueLabel m={b} />
          </span>
          <span className={s.move}>
            <Pick m={b} />
            <span className={s.price}>
              <b>{odds(b.bestOdds!)}</b> {bookName(b.bestBook!)}
            </span>
          </span>
          <span className={s.who}>
            <span className={s.when}>
              <Age seconds={now - b.taken} />
              <small>at {day(b.taken) === day(now) ? hms(b.taken) : kickoffText(b.taken, now)}</small>
            </span>
          </span>
          <span className={s.state}>
            <small data-state={b.gone == null ? "shorter" : undefined}>
              {b.gone === 0 ? (
                "Not seen again"
              ) : b.gone != null ? (
                <>
                  Gone after <b>{span(b.gone)}</b>
                </>
              ) : started ? (
                "There until kick-off"
              ) : (
                <>Still there{b.stands && ", now " + b.stands}</>
              )}
            </small>
          </span>
        </button>
        <button type="button" className={s.call} onClick={() => choose(b)}>
          <span className={s.numbers}>
            <span>
              Then <b>{odds(b.bestOdds!)}</b>
            </span>
            <span>
              {started ? "Last" : "Now"} {b.last != null ? <b>{odds(b.last)}</b> : "not offered"}
            </span>
            <span>
              Fair <b>{odds(b.fair!)}</b>
            </span>
            <span>
              Minimum <b>{odds(b.minimum!)}</b>
            </span>
            <span>
              Edge <b data-edge="Bet">{edgeText(b.edge)}</b>
            </span>
            <i className={s.paper}>Paper, not proven</i>
          </span>
        </button>
        {narrow && active && detail}
      </li>
    );
  };
  const quick = bets.filter((b) => b.gone != null && b.gone < 300).length;
  const count =
    only === "bets" ? bets.length : only ? calls[only].length : view === "steam" ? steamGroups.length : entries.length;
  const show = (next: View) => {
    setView(next);
    setOnly(null);
  };

  return (
    <>
      <div className={s.bar}>
        <div className={s.seg} role="group" aria-label="Show">
          {VIEWS.map(([k, label]) => (
            <button type="button" key={k} aria-pressed={!only && view === k} onClick={() => show(k)}>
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
        <label
          className={s.check}
          title="A pullback is a step down while the odds are still above where they stood an hour before"
        >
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
          <div className={s.verdicts} role="group" aria-label="Paper verdicts right now">
            <span>Right now</span>
            {CALLS.map((k) => (
              <button
                type="button"
                key={k}
                data-call={k}
                aria-pressed={only === k}
                disabled={!calls[k].length && only !== k}
                title={only === k ? "Show the full list again" : "Show only these consensus moves"}
                onClick={() => setOnly(only === k ? null : k)}
              >
                <b>{calls[k].length}</b> {k}
              </button>
            ))}
            <button
              type="button"
              data-list="bets"
              aria-pressed={only === "bets"}
              disabled={!bets.length && only !== "bets"}
              title={only === "bets" ? "Show the full list again" : "Show every Bet of the last 24 hours"}
              onClick={() => setOnly(only === "bets" ? null : "bets")}
            >
              <b>{bets.length}</b> {bets.length === 1 ? "Bet" : "Bets"} in 24h
            </button>
            <button
              type="button"
              data-list="record"
              aria-pressed={record}
              title={record ? "Hide the paper record" : "Every paper Bet with its close, result and profit"}
              onClick={() => setRecord(!record)}
            >
              Paper record
            </button>
            {calls.none > 0 && (
              <small>
                {calls.none} without a verdict ({calls.old ? "odds over 7 minutes old" : "fewer than 3 books"})
              </small>
            )}
            <i className={s.paper}>Paper, not proven</i>
          </div>
          {record && <PaperRecord />}
          {view !== "steam" && !only && <LeadStrip leaders={data.leaders} open={() => show("steam")} />}
          <p className={s.count}>
            <strong>
              {only === "bets"
                ? count + (count === 1 ? " Bet" : " Bets") + " in the last 24 hours"
                : only
                  ? count + " consensus " + (count === 1 ? "move" : "moves") + " marked " + only
                  : count + (count === 1 ? " match" : " matches")}
            </strong>{" "}
            ·{" "}
            {only === "bets"
              ? `rule v3, 2% or more above fair · judged one minute after each move, UK time · ${quick} gone within 5 minutes · fair, minimum and edge are from that minute`
              : `${sortNote} · times are when the odds moved, UK time`}
            {view === "steam" &&
              !only &&
              ` · ${STEAM.minBooks}+ books each ${STEAM.minEach}% shorter or more within ${STEAM.window / 60000} minutes`}
          </p>
          {view === "steam" && !only && <WhoLeads leaders={data.leaders} fallback={data.tally} />}
          {h.chart_failed_day ? (
            <p className={s.alarm} role="alert">
              {h.chart_failed_day} of {h.chart_checked_day} moves in the last 24h do not match their chart record. Treat
              the charts with care until this is cleared.
            </p>
          ) : null}
          {waiting && (
            <p className={s.loading} role="status">
              {problem || "Loading the matches that have started…"}
            </p>
          )}
          {count ? (
            <ol>
              {only === "bets"
                ? bets.slice(0, limit).map(betRow)
                : only
                  ? calls[only].slice(0, limit).map((st) => steamRow([st], true))
                  : view === "steam"
                    ? steamGroups.slice(0, limit).map((group) => steamRow(group))
                    : entries.slice(0, limit).map(row)}
              {count > limit && (
                <li>
                  <button type="button" className={s.link} onClick={() => setLimit(limit + 80)}>
                    Show {Math.min(80, count - limit)} more
                  </button>
                </li>
              )}
            </ol>
          ) : only ? (
            <p className={s.empty}>
              {only === "bets" ? "No Bets in the last 24 hours match these filters." : "No " + only + " right now."}{" "}
              <button type="button" className={s.link} onClick={() => setOnly(null)}>
                Show the full list
              </button>
            </p>
          ) : (
            <p className={s.empty}>
              No {view === "shift" ? "line moves" : view === "steam" ? "consensus moves" : "moves"} match these filters.
              {upcoming && " Started matches are under All 24h."}
              {view === "review" && " Lower the minimum drop to see smaller moves."}
            </p>
          )}
        </section>
        {!narrow && (
          <aside className={s.side}>{detail || <p className={s.empty}>Click a match to see its graph.</p>}</aside>
        )}
      </div>
      <details className={s.feedInfo}>
        <summary>Feed details</summary>
        <p>
          Pre-match odds only, full time and half time. Last odds received {h.at ? hms(h.at) : "never"}.{" "}
          {h.priced ?? "—"} of {h.scheduled ?? h.fixtures} fixtures have odds
          {data.slate.total > 0 && (
            <>
              , in {data.slate.priced} of {data.slate.total} leagues
            </>
          )}
          . {h.missing || 0} failed and {h.unpolled || 0} were not checked in the last scan.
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
