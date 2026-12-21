"use client";

import PriceChart from "./PriceChart";
import Image from "next/image";
import { leagueInfo } from "./leagues";
import { useRouter } from "next/navigation";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, useTransition } from "react";
import s from "./desk.module.css";

import {
  matchGroups,
  lateMove,
  chartIndex,
  seriesOf,
  type History,
  sequenceIndex,
  keyOf,
  fixture,
  checkAt,
  type Order,
  type Move,
  type Step,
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
  };
};

const books: Record<string, string> = {
  crown: "Crown",
  sbobet: "SBOBet",
  macau: "Macau",
  m8bet: "M8bet",
  nova88: "Nova88",
  hkjc: "HKJC",
};
const clock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const time = (t: number) => clock.format(t * 1000);
const price = (v: string) =>
  Number(v).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 6 });
const teams = (m: Move) => m.home + " v " + m.away;
const markets = (sport: string): Record<string, string> =>
  sport === "football"
    ? { "1x2": "1X2 · Match odds", asian_handicap: "Asian handicap", totals: "Goals O/U" }
    : { asian_handicap: "Spread", totals: "Points O/U" };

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
  const interval = due && run ? Math.round(due - run.poll) : 0;
  const warning = !run
    ? "No verified scan. Historical data only."
    : run.state !== "complete"
      ? "Scan interrupted. Check the collector."
      : due && now > due + 60
        ? "Snapshot overdue. Showing historical moves."
        : missing
          ? "Partial coverage. Check missing and unpolled fixtures."
          : "";
  const wait = checked ? Math.max(0, Math.ceil(checked.at + 60 - now)) : 0;
  return (
    <div className={s.refreshBar}>
      <p className={warning ? s.warning : s.note} role="status">
        {warning && <strong>{warning} </strong>}
        {run && (
          <>
            Scan started {time(run.poll)} UK · {run.calls} requests
          </>
        )}
        {due && (
          <>
            {" "}
            · Minimum interval {Math.floor(interval / 60)}m {interval % 60}s · Next eligible {time(due)} UK
          </>
        )}
        {checked && !pending && run && <> · {checked.poll === poll ? "No newer scan" : "Updated"}</>}
      </p>
      <div className={s.refreshActions}>
        <span>Auto-refresh on</span>
        <button
          type="button"
          disabled={pending || wait > 0}
          onClick={refresh}
          title="Check for a newer saved scan. Available once per minute."
        >
          {pending ? "Checking…" : wait ? "Refresh in " + wait + "s" : "↻ Refresh"}
        </button>
      </div>
    </div>
  );
}

function Quote({ m }: { m: Move }) {
  if (m.kind === "shift")
    return (
      <strong>
        {m.old} → {m.new}
      </strong>
    );
  return (
    <>
      <span>{price(m.old)} → </span>
      <strong>{price(m.new)}</strong>
      <small data-drop={Number(m.drop) > 0}>
        {Math.abs(Number(m.drop)).toFixed(2)}% {Number(m.drop) > 0 ? "shorter" : "longer"}
      </small>
    </>
  );
}

const lagText = (seconds: number) =>
  seconds < 60 ? seconds + "s" : Math.floor(seconds / 60) + "m " + (seconds % 60) + "s";

function LeagueLabel({ m }: { m: Move }) {
  const info = leagueInfo(m.sport, m.league, m.competition);
  return (
    <span className={s.leagueLabel} title={info.alias + " · " + m.league}>
      <span className={s.flags} aria-hidden="true">
        {info.flags.length ? (
          info.flags.map((code) => (
            <Image key={code} src={"/flags/" + code + ".png"} alt="" width={20} height={14} unoptimized />
          ))
        ) : (
          <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="10" cy="10" r="8" />
            <ellipse cx="10" cy="10" rx="3.5" ry="8" />
            <path d="M2 10h16" />
          </svg>
        )}
      </span>
      {info.label}
    </span>
  );
}

function quoteGap(steps: Step[], seconds: number) {
  if (seconds > 0) return "+" + lagText(seconds);
  return steps.filter((step) => step.quoteLag === 0).length > 1 ? "Earliest tie" : "Earliest";
}

function Evidence({ steps, m }: { steps?: Step[]; m: Move }) {
  if (!steps) return <>—</>;
  const step = steps.find((x) => x.move === m)!;
  const count = new Set(steps.map((x) => x.move.book)).size;
  return (
    <>
      <strong>{count === 1 ? "Only this book" : quoteGap(steps, step.quoteLag) + " quote"}</strong>
      <small>{count === 1 ? step.role : count + " books · " + step.role}</small>
    </>
  );
}

function BookOrder({ active, steps }: { active: Move; steps?: Step[] }) {
  const count = new Set(steps?.map((x) => x.move.book)).size;
  return (
    <>
      <h2>
        {steps ? "Book by book" : "Selected move"}
        <span>{steps ? count + (count === 1 ? " book" : " books") : books[active.book]}</span>
      </h2>
      <h3>
        {teams(active)}
        <LeagueLabel m={active} />
        <span className={s.pick}>
          <Selection m={active} />
        </span>
      </h3>
      <ol className={s.sequence} aria-label="Selected move evidence">
        {(steps
          ? [...steps].sort((a, b) => a.move.quoted - b.move.quoted || a.move.received - b.move.received)
          : [{ move: active, role: active.kind === "shift" ? "Line shift" : "Longer", lag: 0, quoteLag: 0 }]
        ).map(({ move: m, role, lag, quoteLag }) => (
          <li key={keyOf(m)} data-selected={m === active}>
            <div className={s.stepHead}>
              <b>{books[m.book]}</b>
              <span>{steps && count > 1 ? "Quote · " + quoteGap(steps, quoteLag) : role}</span>
            </div>
            <div className={s.stepPrice}>
              <Quote m={m} />
            </div>
            <dl className={s.clocks}>
              <dt>Provider quote</dt>
              <dd>{time(m.quoted)}</dd>
              <dt>
                Spotted
                {steps && count > 1 && (
                  <>
                    {" "}
                    · {role}
                    {lag > 0 && " +" + lagText(lag)}
                  </>
                )}
              </dt>
              <dd>{time(m.received)}</dd>
            </dl>
          </li>
        ))}
      </ol>
      {steps && (
        <details className={s.rules}>
          <summary>How book order works</summary>
          <p>
            Books are ordered by provider quote time. Quote gaps are relative to the earliest timestamp on
            this selection. The timestamp covers the whole line and cannot prove exactly when one side
            changed. Every shortening on this exact selection counts, including moves below the review
            threshold. The first scan opens a fixed 10-minute window. Books first seen in that scan tie, even
            if their quote times differ.
          </p>
          <p>
            Another book in a later scan confirms. A repeat from the same book is a further drop. The delay
            measures time between our receipts.
          </p>
        </details>
      )}
    </>
  );
}

function Selection({ m }: { m: Move }) {
  const value = Number(m.line) * (m.side === "away" ? -1 : 1);
  const line = m.market === "asian_handicap" ? (value > 0 ? "+" : "") + String(value) : m.line;
  return (
    <>
      {markets(m.sport)[m.market]}
      <small>
        {m.kind === "shift"
          ? m.market === "asian_handicap"
            ? "Main home line"
            : "Main line"
          : [m.side, line].join(" ")}
      </small>
    </>
  );
}

// Keep filters when switching sport. Session only, per browser tab.
const SAVED = "odds-drop-desk-filters";
function savedFilters(): Record<string, unknown> {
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
  const [query, setQuery] = useState("");
  const [view, setView] = useState("review");
  const [threshold, setThreshold] = useState(String(data.threshold));
  const [hideLate, setHideLate] = useState(true);
  const [confirmedFirst, setConfirmedFirst] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [outside, setOutside] = useState("");
  const [selected, setSelected] = useState("");
  const [sort, setSort] = useState<Order>("largest");
  const [upcomingFrom, setUpcomingFrom] = useState(0);
  useEffect(() => {
    // Read after mount so the server render and hydration always agree.
    // A one-time restore from browser storage is the intended use here.
    /* eslint-disable react-hooks/set-state-in-effect */
    const f = savedFilters();
    if (typeof f.book === "string") setBook(f.book);
    if (typeof f.query === "string") setQuery(f.query);
    if (typeof f.threshold === "string") setThreshold(f.threshold);
    if (typeof f.hideLate === "boolean") setHideLate(f.hideLate);
    if (typeof f.confirmedFirst === "boolean") setConfirmedFirst(f.confirmedFirst);
    if (f.view === "review" || f.view === "drops" || f.view === "all" || f.view === "shift") setView(f.view);
    if (f.sort === "largest" || f.sort === "newest") setSort(f.sort);
    setLoaded(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);
  useEffect(() => {
    if (!loaded) return;
    try {
      window.sessionStorage.setItem(
        SAVED,
        JSON.stringify({ book, query, threshold, hideLate, confirmedFirst, view, sort }),
      );
    } catch {
      // Storage can be unavailable. Filters then reset on sport change.
    }
  }, [loaded, book, query, threshold, hideLate, confirmedFirst, view, sort]);
  useEffect(() => {
    if (sort !== "soonest") return;
    const update = () => setUpcomingFrom(Date.now() / 1000);
    const next = data.moves.reduce(
      (soonest, m) => (m.kickoff > upcomingFrom ? Math.min(soonest, m.kickoff) : soonest),
      Infinity,
    );
    const timer = Number.isFinite(next)
      ? window.setTimeout(update, Math.min(2_147_483_647, Math.max(20, next * 1000 - Date.now() + 10)))
      : undefined;
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [data, sort, upcomingFrom]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const charts = useMemo(() => chartIndex(data.moves, data.history), [data]);
  const sequences = useMemo(() => sequenceIndex([...(data.leadIn ?? []), ...data.moves]), [data]);
  const h = data.health;
  const slate = data.leagues ?? [];
  const available = new Map(slate.map((l) => [l.league, l.competition]));
  for (const m of data.moves) if (m.league) available.set(m.league, m.competition);
  const labels = new Map(Array.from(available, ([id, raw]) => [id, leagueInfo(data.sport, id, raw)]));
  const options = Array.from(labels).sort((a, b) => a[1].label.localeCompare(b[1].label, "en"));
  const chosen = slate.find((l) => l.league === league);
  const leagueCounts = new Map(slate.map((l) => [l.league, l]));
  const cutoff = Number(threshold) > 0 ? Number(threshold) : data.threshold;
  const changes = data.moves.filter(
    (m) =>
      (sort !== "soonest" || m.kickoff > upcomingFrom) &&
      (!league || league === m.league) &&
      (!book || book === m.book) &&
      (!market || market === m.market) &&
      (teams(m) + " " + (labels.get(m.league)?.search ?? m.competition))
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const review = changes.filter(
    (m) => m.kind === "price" && Number(m.drop) >= cutoff && !(hideLate && lateMove(m)),
  );
  const shifts = changes.filter((m) => m.kind === "shift");
  const order = view === "shift" && sort === "largest" ? "newest" : sort;
  const bookCount = (m: Move) => new Set((sequences.get(m) ?? [{ move: m }]).map((x) => x.move.book)).size;
  const groups = matchGroups(changes, view, cutoff, order, {
    hideLate,
    books: confirmedFirst ? bookCount : undefined,
  });
  const visible = groups.flat();
  const filtered = visible.find((m) => keyOf(m) === selected);
  const external =
    outside && filtered
      ? data.moves.find((m) => fixture(m) === fixture(filtered) && keyOf(m) === outside)
      : undefined;
  const active = external || filtered || groups[0]?.[0];
  const history = useMemo(
    () => (active ? data.moves.filter((m) => fixture(m) === fixture(active)) : []),
    [data, active],
  );
  const choose = (m: Move, reveal = true) => {
    setSelected(keyOf(m));
    setOutside("");
    document.getElementById("match-history")?.scrollTo({ top: 0 });
    if (reveal && window.matchMedia("(max-width: 1100px)").matches)
      document.getElementById("match-history")?.scrollIntoView({ block: "start" });
  };
  const inspect = (m: Move) => {
    if (visible.includes(m)) choose(m, false);
    else {
      const owner = groups.find((g) => fixture(g[0]) === fixture(m));
      if (owner) {
        setSelected(keyOf(owner[0]));
        setOutside(keyOf(m));
      }
    }
    document.getElementById("match-history")?.scrollTo({ top: 0 });
  };
  const toggle = (lead: Move, open: boolean) => {
    const id = fixture(lead);
    const next = new Set(expanded);
    if (open) next.delete(id);
    else next.add(id);
    setExpanded(next);
    choose(lead, false);
  };
  const orders = [
    ["largest", "Largest"],
    ["newest", "Newest"],
    ["soonest", "Starting soonest"],
  ] as const;
  return (
    <>
      <section className={s.stats} aria-label="Last poll">
        <div>
          <small>Last receipt</small>
          {h.at ? time(h.at) : "No poll"}
        </div>
        <div>
          <small>Priced / scheduled</small>
          {h.priced ?? "—"} / {h.scheduled ?? h.fixtures} fixtures
        </div>
        <div>
          <small>Recent quotes</small>
          {h.fresh || 0} / {h.total || 0}
        </div>
        <div>
          <small>Provider flagged stale</small>
          {h.total && h.flagged != null ? ((100 * h.flagged) / h.total).toFixed(1) + "%" : "—"}
        </div>
      </section>
      <p className={s.note} role="status">
        {slate.length > 0 && (
          <strong>
            {slate.filter((l) => l.priced > 0).length} of {slate.length} scheduled leagues priced ·{" "}
          </strong>
        )}
        {h.missing || 0} missing · {h.unpolled || 0} unpolled.
        {h.flagged != null ? (
          <>
            {" "}
            {h.retained != null && <strong>{h.retained} older open quotes kept as baselines. </strong>}
            Age checks · {h.flagged} provider flagged · {h.old_snapshot} in snapshots over 5 min ·{" "}
            {h.old_quote} individual quotes over 5 min · {h.invalid_clock} invalid clocks.
          </>
        ) : (
          <> Detailed age checks unavailable for this snapshot.</>
        )}
      </p>
      <div className={s.controls}>
        <label>
          League
          <select value={league} onChange={(e) => setLeague(e.target.value)}>
            <option value="">All leagues</option>
            {options.map(([id, name]) => {
              const l = leagueCounts.get(id);
              return (
                <option key={id} value={id}>
                  {name.label} · {l ? l.priced + "/" + l.scheduled + " priced" : "earlier moves"}
                </option>
              );
            })}
          </select>
        </label>
        <label>
          Search
          <input
            type="search"
            placeholder="Team, league or country"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <label>
          Book
          <select value={book} onChange={(e) => setBook(e.target.value)}>
            <option value="">All books</option>
            {Object.entries(books).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Market
          <select value={market} onChange={(e) => setMarket(e.target.value)}>
            <option value="">All markets</option>
            {Object.entries(markets(data.sport)).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Min drop %
          <input
            type="number"
            min="0.01"
            max="100"
            step="0.01"
            value={threshold}
            onChange={(e) => setThreshold(e.target.value)}
          />
        </label>
      </div>
      {league && (
        <p className={s.note} role="status">
          {labels.get(league)?.label} · {labels.get(league)?.alias} · {league} ·{" "}
          {chosen
            ? chosen.scheduled +
              " scheduled · " +
              chosen.priced +
              " priced · " +
              chosen.eligible +
              " with recent quotes"
            : "No fixtures in the latest poll"}
        </p>
      )}
      <div className={s.toolbar}>
        <div className={s.views} role="group" aria-label="Show moves">
          {[
            ["review", "Review", review.length],
            ["drops", "All drops", changes.filter((m) => m.kind === "price" && Number(m.drop) > 0).length],
            ["all", "All price changes", changes.length - shifts.length],
            ["shift", "Main lines", shifts.length],
          ].map(([key, label, n]) => (
            <button
              key={key}
              aria-pressed={view === key}
              onClick={() => {
                setView(String(key));
                setSelected("");
              }}
            >
              {label} · {n}
            </button>
          ))}
        </div>
        <div className={s.views} role="group" aria-label="Sort">
          <span>Sort</span>
          {orders
            .filter(([k]) => view !== "shift" || k !== "largest")
            .map(([k, label]) => (
              <button
                type="button"
                key={k}
                aria-pressed={order === k}
                onClick={() => {
                  if (k === "soonest") setUpcomingFrom(Date.now() / 1000);
                  setSort(k);
                  setSelected("");
                }}
              >
                {label}
              </button>
            ))}
        </div>
      </div>
      {view === "review" && (
        <div className={s.views} role="group" aria-label="Review options">
          <button type="button" aria-pressed={confirmedFirst} onClick={() => setConfirmedFirst(!confirmedFirst)}>
            Multi-book first
          </button>
          <button type="button" aria-pressed={hideLate} onClick={() => setHideLate(!hideLate)}>
            Hide final 5 min
          </button>
        </div>
      )}
      {view === "review" && (
        <p className={s.note}>
          One row per match. Expand to see smaller drops across matching markets and books. The chart includes
          drifts and recoveries.
          {confirmedFirst && " Drops seen at two or more books lead under Largest."}
          {hideLate && " Drops spotted in the last 5 minutes before kick-off stay inside each match."}
        </p>
      )}
      <div className={s.grid}>
        <section className={s.panel}>
          <h2>
            {(view === "review" ? "Review" : "Moves") +
              " · " +
              groups.length +
              (groups.length === 1 ? " match" : " matches")}
            <span>
              24h to snapshot ·{" "}
              {order === "largest"
                ? "biggest % drop first"
                : order === "newest"
                  ? "newest match first · biggest drop shown"
                  : "upcoming only"}
            </span>
          </h2>
          {visible.length ? (
            <div className={s.scroll} key={view + order}>
              <table>
                <thead>
                  <tr>
                    <th>Fixture / kick-off</th>
                    <th>Book / selection</th>
                    <th>{view === "shift" ? "Line" : "Price"}</th>
                    <th>Spotted / age</th>
                    <th>Quote order</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((group) => {
                    const lead = group[0];
                    const id = fixture(lead);
                    const open = expanded.has(id);
                    const latest = group.reduce(
                      (prev, m) =>
                        (view !== "review" || Number(m.drop) >= cutoff) && m.poll > prev.poll ? m : prev,
                      lead,
                    );
                    return (
                      <Fragment key={id}>
                        {(open ? group : [lead]).map((m) => (
                          <tr
                            key={keyOf(m)}
                            data-child={m !== lead}
                            data-active={m === active || (m === lead && !open && fixture(active) === id)}
                            onClick={() => {
                              choose(m);
                              if (m === lead && group.length > 1 && !open)
                                setExpanded(new Set(expanded).add(id));
                            }}
                          >
                            <td>
                              <button
                                type="button"
                                aria-pressed={m === active}
                                aria-label={[
                                  "Show timeline for",
                                  teams(m),
                                  books[m.book],
                                  m.market,
                                  m.side,
                                  m.line,
                                  time(m.received),
                                ].join(" ")}
                              >
                                {teams(m)}
                              </button>
                              <small>
                                <LeagueLabel m={m} />
                                {time(m.kickoff)}
                              </small>
                              {m === lead && group.length > 1 && (
                                <button
                                  type="button"
                                  className={s.expand}
                                  aria-expanded={open}
                                  onClick={(event) => {
                                    event.stopPropagation();
                                    toggle(lead, open);
                                  }}
                                >
                                  {open
                                    ? "▴ Collapse match"
                                    : "▾ " +
                                      (group.length - 1) +
                                      " more " +
                                      (view === "review"
                                        ? group.length === 2
                                          ? "drop"
                                          : "drops"
                                        : "changes")}
                                </button>
                              )}
                            </td>
                            <td>
                              <strong>{books[m.book]}</strong>
                              <br />
                              <Selection m={m} />
                            </td>
                            <td>
                              <Quote m={m} />
                            </td>
                            <td>
                              {time(m.received)}
                              {m === lead && order === "newest" && latest.poll !== lead.poll && (
                                <small className={s.latest}>Latest {time(latest.received)}</small>
                              )}
                              <small>{Math.floor(m.received - m.quoted)}s old</small>
                              {m.kind === "price" && lateMove(m) && <small className={s.late}>Final 5 min</small>}
                            </td>
                            <td>
                              <Evidence m={m} steps={sequences.get(m)} />
                            </td>
                          </tr>
                        ))}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className={s.empty} role="status">
              {view === "shift"
                ? "No verified main-line shifts. Alternate lines do not count."
                : view === "review" && changes.length
                  ? "No moves meet this threshold. Select All drops for smaller moves."
                  : order === "soonest"
                    ? "No matching upcoming moves. Choose Newest to include earlier kickoffs."
                    : "No matching changes. First prices establish a baseline."}
            </p>
          )}
        </section>
        <aside className={s.panel} id="match-history">
          {active ? (
            <>
              <PriceChart
                key={seriesOf(active)}
                active={active}
                index={charts}
                history={history}
                select={inspect}
              />
              <BookOrder key={keyOf(active)} active={active} steps={sequences.get(active)} />
              <h2>
                Match timeline <span>All books · newest first</span>
              </h2>
              <ol key={fixture(active)} className={s.timeline}>
                {history.map((m, i) => (
                  <li key={i} data-current={m === active}>
                    <button
                      type="button"
                      className={s.replay}
                      onClick={() => {
                        inspect(m);
                        document.getElementById("match-history")?.scrollIntoView({ block: "start" });
                      }}
                    >
                      {m === active ? "Selected" : "View " + (m.kind === "price" ? "chart" : "shift")}
                    </button>
                    <small>
                      {books[m.book]} · Spotted {time(m.received)}
                    </small>
                    <Selection m={m} />
                    <Quote m={m} />
                    <small>Provider quote {time(m.quoted)}</small>
                    <small>
                      UK after move ·{" "}
                      {m.uk
                        ? m.uk.book + " " + price(String(m.uk.price)) + " at " + time(m.uk.at)
                        : "unknown"}
                    </small>
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p className={s.empty}>Choose a fixture in the moves list.</p>
          )}
        </aside>
      </div>
      <p className={s.note}>
        Times are UK. Quote age is measured at receipt. Book order compares the same fixture, market, period,
        line and side within 10 minutes. Books spotted in the same first scan tie. A UK price cannot establish
        stake or execution.
      </p>
    </>
  );
}
