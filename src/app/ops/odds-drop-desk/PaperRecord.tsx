"use client";

import { useEffect, useState } from "react";
import { bookName, day, hm, odds } from "./books";
import s from "./desk.module.css";
import { leagueByName } from "./leagues";
import { marketTag, selectionLabel } from "./moves";
import { API } from "./query";
import { groupName, PAIRS } from "./record";

// The lab's record of every paper Bet: taken one minute after its move, then
// judged against the close and the final score. The lab is the judge; the desk
// only shows what it saved.
type Total = {
  group: string;
  bets: number;
  matches: number;
  priced: number;
  clv: number | null;
  clv_range: [number, number] | null;
  settled: number;
  roi: number | null;
  roi_range: [number, number] | null;
  units: number;
};
type Bet = {
  sport: string;
  home: string | null;
  away: string | null;
  league: string;
  kickoff: number;
  market: string;
  period: string;
  line: string;
  side: string;
  grade: string;
  taken: number;
  book: string;
  odds: number;
  fair: number;
  minimum: number;
  edge: number;
  close: number | null;
  clv: number | null;
  score: string | null;
  profit: number | null;
  test: boolean;
  // Rule v3, the one the desk shows, calls it too. Absent in records from before v3.
  v3?: boolean;
  // Two Bets on one match that backed opposite teams.
  pair?: "turn" | "turned" | null;
};
type Paper = {
  written: number;
  rule: string;
  test_from: number;
  v3_from?: number;
  stake: string;
  bets: Bet[];
  totals: { test: Total[]; earlier: Total[] };
};

const signed = (v: number, digits = 1) => (v < 0 ? "−" : "+") + Math.abs(v).toFixed(digits);
const pct = (v: number | null, range: [number, number] | null) =>
  v == null ? "n/a" : signed(v) + "%" + (range ? " (" + signed(range[0]) + " to " + signed(range[1]) + ")" : "");
// The table's own colours: "down" is the green of a good number, "up" the amber of a bad one.
const dir = (v: number | null) => (v == null || v === 0 ? undefined : v > 0 ? "down" : "up");
const stamp = (t: number) => day(t) + " " + hm(t);

export default function PaperRecord() {
  const [data, setData] = useState<Paper | "none" | "failed" | null>(null);
  const [set, setSet] = useState<"test" | "earlier">("test");
  useEffect(() => {
    let live = true;
    fetch(API + "?record=1", { cache: "no-store" })
      .then(
        async (r): Promise<Paper | "none" | "failed"> =>
          r.status === 204 ? "none" : r.ok ? ((await r.json()) as Paper) : "failed",
      )
      .catch((): "failed" => "failed")
      .then((found) => {
        if (live) setData(found);
      });
    return () => {
      live = false;
    };
  }, []);

  if (data == null || data === "none" || data === "failed")
    return (
      <details className={s.leaders + " " + s.record} open>
        <summary>Paper record</summary>
        <p className={s.fine}>
          {data == null
            ? "Loading the paper record..."
            : data === "none"
              ? "No paper record yet. The lab writes it after its next run."
              : "The paper record could not be read just now."}
        </p>
      </details>
    );

  const totals = data.totals[set];
  const bets = data.bets.filter((b) => b.test === (set === "test"));
  return (
    <details className={s.leaders + " " + s.record} open>
      <summary>
        Paper record <small>· rule {data.rule} · {data.stake} · written {stamp(data.written)}</small>
      </summary>
      <div className={s.seg} role="group" aria-label="Which matches">
        <button type="button" aria-pressed={set === "test"} onClick={() => setSet("test")}>
          Test matches
        </button>
        <button type="button" aria-pressed={set === "earlier"} onClick={() => setSet("earlier")}>
          Earlier, already seen
        </button>
      </div>
      <p className={s.fine}>
        {set === "test"
          ? "Matches that kicked off from " + stamp(data.test_from) + " UK, after the rule was fixed. Only these count as evidence."
          : "Matches the rule had already seen when it was fixed. They prove nothing and are here for reference."}{" "}
        Each Bet is taken one minute after the move at the best odds then on offer. Not proven.
      </p>
      {data.v3_from != null && (
        <p className={s.fine}>
          This record keeps every rule v2 Bet, 1% or more above fair. The ones marked v3 are 2% or more above fair, the
          rule the rest of this page uses. The test of rule v3 counts matches from {stamp(data.v3_from)} UK.
        </p>
      )}
      {!totals.length ? (
        <p className={s.fine}>No Bets here yet.</p>
      ) : (
        <>
          <table className={s.books}>
            <thead>
              <tr>
                <th>Group</th>
                <th>Bets</th>
                <th>Matches</th>
                <th title="Odds taken times the margin-free closing chance, minus one. 95% range, drawing whole matches.">
                  Against the close
                </th>
                <th>Settled</th>
                <th title="Profit per unit staked on settled Bets. 95% range, drawing whole matches.">ROI</th>
                <th title="Profit in units at 1 unit a Bet">Units</th>
              </tr>
            </thead>
            <tbody>
              {totals.map((t) => (
                <tr key={t.group}>
                  <th>{groupName(t.group, bets)}</th>
                  <td>{t.bets}</td>
                  <td>{t.matches}</td>
                  <td data-dir={dir(t.clv)}>
                    {pct(t.clv, t.clv_range)} <small>{t.priced}</small>
                  </td>
                  <td>{t.settled}</td>
                  <td data-dir={dir(t.roi)}>{pct(t.roi, t.roi_range)}</td>
                  <td data-dir={dir(t.settled ? t.units : null)}>{t.settled ? signed(t.units, 2) : "n/a"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className={s.fine}>
            Small numbers are the Bets with a close on that line. A range in brackets needs at least 8 matches. Under about
            150 Bets, treat ROI as noise and read the close.
          </p>
          {bets.some((b) => b.pair) && (
            <p className={s.fine}>
              Turn: the Bet went against an earlier Bet on the same match. Turned: a later Bet backed the other team.
            </p>
          )}
          <table className={s.books}>
            <thead>
              <tr>
                <th>Match</th>
                <th>Kick-off</th>
                <th>Bet</th>
                <th>Grade</th>
                <th>Taken</th>
                <th title="Best odds one minute after the move, and the book">Odds</th>
                <th>Fair</th>
                <th title="Margin-free closing odds of the six books on the same line">Close</th>
                <th>Against the close</th>
                <th>Score</th>
                <th title="Profit at 1 unit. Quarter lines settle as two half stakes.">Profit</th>
              </tr>
            </thead>
            <tbody>
              {bets.map((b) => (
                <tr key={b.sport + b.home + b.away + b.market + b.period + b.line + b.side + b.taken}>
                  <th>
                    {b.home} v {b.away}
                    <small>{leagueByName(b.sport, b.league)}</small>
                  </th>
                  <td>{stamp(b.kickoff)}</td>
                  <td>
                    {marketTag(b.sport, b.market, b.period)} {selectionLabel(b)}
                    {b.pair && PAIRS[b.pair] && (
                      <span className={s.pair} title={PAIRS[b.pair].title}>
                        {PAIRS[b.pair].label}
                      </span>
                    )}
                  </td>
                  <td>
                    {b.grade}
                    {b.v3 && <small title="Also a Bet in rule v3: 2% or more above fair"> v3</small>}
                  </td>
                  <td>{stamp(b.taken)}</td>
                  <td>
                    <b>{odds(b.odds)}</b> <small>{bookName(b.book)}</small>
                  </td>
                  <td>{odds(b.fair)}</td>
                  <td>{b.close == null ? "none" : odds(b.close)}</td>
                  <td data-dir={dir(b.clv)}>{b.clv == null ? "n/a" : signed(b.clv) + "%"}</td>
                  <td>{b.score ?? "pending"}</td>
                  <td data-dir={dir(b.profit)}>{b.profit == null ? "pending" : signed(b.profit, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </details>
  );
}
