"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import s from "./desk.module.css";

type Move = {
  poll: number;
  sport: string;
  event: string;
  home: string;
  away: string;
  kickoff: number;
  competition: string;
  league: string;
  book: string;
  market: string;
  side: string;
  line: string;
  kind: "price" | "shift";
  old: string;
  new: string;
  drop: number | null;
  received: number;
  quoted: number;
  books: string[];
  leaders: string[];
  lag: number | null;
  uk: { at: number; book: string; price: number } | null;
};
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
  leagues?: { league: string; competition: string; scheduled: number; priced: number; eligible: number }[];
  moves: Move[];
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
const names = (list: string[]) => list.map((b) => books[b]).join(", ");
const match = (m: Move) => m.event + "/" + m.kickoff;
const teams = (m: Move) => m.home + " v " + m.away;
const markets = (sport: string): Record<string, string> =>
  sport === "football"
    ? { "1x2": "1X2", asian_handicap: "Asian handicap", totals: "Goals" }
    : { asian_handicap: "Spread", totals: "Points" };

export function PollStatus({ run, missing }: { run?: Run | null; missing: boolean }) {
  const router = useRouter();
  const [now, setNow] = useState<number | null>(null);
  const due = run?.due;
  useEffect(() => {
    let refreshAfter = 0;
    const check = () => {
      const seconds = Date.now() / 1000;
      setNow(seconds);
      if (document.visibilityState !== "visible") return;
      if (seconds >= refreshAfter && (!due || seconds >= due)) {
        refreshAfter = seconds + 60;
        router.refresh();
      }
    };
    const timer = window.setInterval(check, 15000);
    const first = window.setTimeout(() => {
      refreshAfter = Date.now() / 1000 + 30;
      check();
    }, 0);
    document.addEventListener("visibilitychange", check);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [router, due]);
  if (!run) return <p className={s.warning}>No verified poll schedule. Historical data only.</p>;
  const interval = due ? Math.round(due - run.poll) : 0;
  const overdue = due && now && now > due + 60;
  const warning = run.state !== "complete" ? "Scan interrupted. Check the collector."
    : overdue ? "Snapshot overdue. Showing historical moves."
    : missing ? "Partial coverage. Check missing and unpolled fixtures." : "";
  return (
    <p className={warning ? s.warning : s.note} role="status">
      {warning && <strong>{warning} </strong>}
      Scan started {time(run.poll)} UK · {run.calls} requests
      {due && <> · Minimum interval {Math.floor(interval / 60)}m {interval % 60}s · Next eligible {time(due)} UK</>}
    </p>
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

function Evidence({ m }: { m: Move }) {
  if (!m.leaders.length) return <>—</>;
  const others = m.books.filter((b) => !m.leaders.includes(b));
  return (
    <>
      {m.leaders.length > 1 ? "Tie · " : "First · "}
      {names(m.leaders)}
      <small>{others.length ? names(others) + " · first +" + m.lag + "s" : "No later confirmation"}</small>
    </>
  );
}

function Selection({ m }: { m: Move }) {
  const line = m.market === "asian_handicap" && m.side === "away" ? String(-Number(m.line)) : m.line;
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

export default function Board({ data }: { data: Snapshot }) {
  const [league, setLeague] = useState("");
  const [book, setBook] = useState("");
  const [market, setMarket] = useState("");
  const [query, setQuery] = useState("");
  const [view, setView] = useState("review");
  const [threshold, setThreshold] = useState(String(data.threshold));
  const [selected, setSelected] = useState("");
  const h = data.health;
  const slate = data.leagues ?? [];
  const available = new Map(slate.map((l) => [l.league, l.competition]));
  for (const m of data.moves) if (m.league) available.set(m.league, m.competition);
  const options = Array.from(available).sort((a, b) => a[1].localeCompare(b[1]));
  const chosen = slate.find((l) => l.league === league);
  const leagueCounts = new Map(slate.map((l) => [l.league, l]));
  const cutoff = Number(threshold) > 0 ? Number(threshold) : data.threshold;
  const changes = data.moves.filter(
    (m) =>
      (!league || league === m.league) &&
      (!book || book === m.book) &&
      (!market || market === m.market) &&
      (teams(m) + " " + m.competition).toLowerCase().includes(query.trim().toLowerCase()),
  );
  const review = changes.filter((m) => m.kind === "price" && Number(m.drop) >= cutoff);
  const shifts = changes.filter((m) => m.kind === "shift");
  const visible = (
    view === "review" ? review : view === "shift" ? shifts : changes.filter((m) => m.kind === "price")
  ).sort(
    (a, b) =>
      b.poll - a.poll ||
      Object.keys(books).indexOf(a.book) - Object.keys(books).indexOf(b.book) ||
      b.received - a.received,
  );
  const active = visible.find((m) => match(m) === selected) ?? visible[0];
  const history = active ? data.moves.filter((m) => match(m) === match(active)) : [];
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
            Age checks · {h.flagged} provider flagged · {h.old_snapshot} in snapshots over 5 min
            · {h.old_quote} individual quotes over 5 min · {h.invalid_clock} invalid clocks.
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
                  {name} · {l ? l.priced + "/" + l.scheduled + " priced" : "earlier moves"}
                </option>
              );
            })}
          </select>
        </label>
        <label>
          Search
          <input
            type="search"
            placeholder="Search matches"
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
          {available.get(league)} · {league} ·{" "}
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
      <div className={s.views}>
        {[
          ["review", "Review", review.length],
          ["all", "All price changes", changes.length - shifts.length],
          ["shift", "Main lines", shifts.length],
        ].map(([key, label, n]) => (
          <button key={key} aria-pressed={view === key} onClick={() => setView(String(key))}>
            {label} · {n}
          </button>
        ))}
      </div>
      <div className={s.grid}>
        <section className={s.panel}>
          <h2>
            Moves <span>24h to snapshot · newest poll first</span>
          </h2>
          {visible.length ? (
            <div className={s.scroll}>
              <table>
                <thead>
                  <tr>
                    <th>Fixture / kick-off</th>
                    <th>Book / selection</th>
                    <th>{view === "shift" ? "Line" : "Price"}</th>
                    <th>Spotted / age</th>
                    <th>Feed order</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((m, i) => (
                    <tr key={i} data-active={match(m) === match(active)}>
                      <td>
                        <button
                          onClick={() => {
                            setSelected(match(m));
                            if (window.matchMedia("(max-width: 1050px)").matches)
                              document.getElementById("match-history")?.scrollIntoView();
                          }}
                          aria-label={"Show timeline for " + teams(m)}
                        >
                          {teams(m)}
                        </button>
                        <small>
                          {m.competition} · {time(m.kickoff)}
                        </small>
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
                        <small>{Math.floor(m.received - m.quoted)}s old</small>
                      </td>
                      <td>
                        <Evidence m={m} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className={s.empty} role="status">
              {view === "shift"
                ? "No verified main-line shifts. Alternate lines do not count."
                : view === "review" && changes.length
                  ? "No moves meet this threshold. See all price changes."
                  : "No matching changes. First prices establish a baseline."}
            </p>
          )}
        </section>
        <aside className={s.panel} id="match-history">
          <h2>
            Match timeline <span>All books</span>
          </h2>
          {active ? (
            <>
              <h3>{teams(active)}</h3>
              <ol key={match(active)} className={s.timeline}>
                {history.map((m, i) => (
                  <li key={i}>
                    <small>
                      {time(m.received)} · {books[m.book]}
                    </small>
                    <Selection m={m} />
                    <Quote m={m} />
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
        Quote age at receipt. Feed order groups same-side drops on the same line within 10 minutes. Books
        first seen in one poll tie. A displayed UK price gives no evidence of stake or execution.
      </p>
    </>
  );
}
