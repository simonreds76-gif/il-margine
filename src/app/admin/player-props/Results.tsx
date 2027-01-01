"use client";

import { useMemo, useState } from "react";

import ModelProfitChart from "@/components/model-monitor/ModelProfitChart";
import { APART, CARDS, inMarket, FOULS_WON, PLAYER_MARKETS, playerHistory, sums, type LoggedPick, type PaperTest, type PlayerRecord, type Sums } from "@/lib/player-props-record";

const signed = (n: number, digits: number, suffix: string) => `${n > 0 ? "+" : ""}${n.toFixed(digits)}${suffix}`;
const tone = (n: number | null) => (!n ? "text-slate-200" : n > 0 ? "text-emerald-300" : "text-rose-300");
const when = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { timeZone: "Europe/London", day: "numeric", month: "short" });
const control =
  "min-h-11 w-full min-w-0 rounded-lg border border-slate-600 bg-slate-950 px-3 text-sm text-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-300";

const label = (market: string) => PLAYER_MARKETS[market] ?? FOULS_WON[market] ?? CARDS[market] ?? market;

const splits = {
  market: (p: LoggedPick) => [label(p.market)],
  grade: (p: LoggedPick) => [p.market === "cards" ? (p.grade === "B" ? "Edge 10% or more" : "Edge 5 to 10%") : `Grade ${p.grade}`],
  book: (p: LoggedPick) => p.books,
  league: (p: LoggedPick) => [p.league ?? "League to be confirmed"],
} as const;
type Split = keyof typeof splits;

function Line({ name, s, strong }: { name: string; s: Sums; strong?: boolean }) {
  const cell = "px-3 py-2.5 text-right tabular-nums whitespace-nowrap";
  return (
    <tr className={`border-t border-slate-800 ${strong ? "bg-slate-900/70 font-semibold" : ""}`}>
      <th scope="row" className="px-3 py-2.5 text-left font-medium">{name}</th>
      <td className={cell}>{s.settled}</td>
      <td className={`${cell} ${tone(s.roi)}`}>{s.roi === null ? "-" : signed(s.roi, 1, "%")}</td>
      <td className={`${cell} ${tone(s.settled ? s.units : null)}`}>{s.settled ? signed(s.units, 2, "u") : "-"}</td>
      <td className={cell}>{s.won}<span className="text-slate-400"> / {s.expected.toFixed(1)}</span></td>
      <td className={`${cell} text-slate-400`}>{s.range ? `${signed(s.range[0], 0, "")} to ${signed(s.range[1], 0, "%")}` : "-"}</td>
      <td className={cell}>{s.waiting + s.held}</td>
      <td className={cell}>{s.void}</td>
    </tr>
  );
}

export default function Results({ record, test = null }: { record: PlayerRecord; test?: PaperTest | null }) {
  const trial = test !== null, cards = test === "cards", long = test === "long-odds";
  const markets = cards ? CARDS : trial && !long ? FOULS_WON : PLAYER_MARKETS;
  const [stage, setStage] = useState<LoggedPick["stage"]>(cards || long ? "expected" : "official");
  const [grade, setGrade] = useState<"AB" | "A" | "B" | "C" | "all">(trial ? "all" : "AB");
  const [market, setMarket] = useState(trial ? "all" : "main");
  const [split, setSplit] = useState<Split>(long ? "market" : trial ? "grade" : "market");
  const [shown, setShown] = useState(30);
  const picks = useMemo(() => record.picks.filter((p) => p.stage === stage && inMarket(p, market) &&
    (grade === "all" || (grade === "AB" ? p.grade !== "C" : p.grade === grade))), [record, stage, grade, market]);
  const groups = useMemo(() => {
    const m = new Map<string, LoggedPick[]>();
    if (split === "market" && (market === "all" || market === "main")) for (const [key, label] of Object.entries(markets)) if (market === "all" || !APART.includes(key)) m.set(label, []);
    for (const p of picks) for (const key of splits[split](p)) m.set(key, [...(m.get(key) ?? []), p]);
    return [...m].sort(([a, x], [b, y]) => (split === "book" || split === "league" ? y.length - x.length : split === "grade" ? a.localeCompare(b) : 0));
  }, [picks, split, market, markets]);
  const total = sums(picks);
  const name = cards ? "Cards test" : long ? "Long odds test" : trial ? "Fouls won" : market === "all" || market === "main" ? "Player props" : market === "boost" ? "Bench Boost" : `Player ${markets[market].toLowerCase()}`;
  return (
    <>
      {cards && (
        <p className="mb-4 rounded-xl border border-amber-700/70 bg-amber-400/5 p-4 text-sm leading-relaxed text-amber-100">
          <strong>Paper test, not for tips.</strong> Player to be booked, at the best odds of all UK bookmakers we read. Edge of 5% or more, taken once, up to 48 hours before kick-off. First look after 300 settled bets, verdict after 1,000 or on 31 May 2027.
        </p>
      )}
      {long && (
        <p className="mb-4 rounded-xl border border-amber-700/70 bg-amber-400/5 p-4 text-sm leading-relaxed text-amber-100">
          <strong>Paper test, not for tips.</strong> Odds of 5.01 to 7.00 at the best price of all bookmakers, only where he has no normal pick in that market and it is not a rare line. About one in five should win. Each bet counts once, at the first price. First look after 100 settled bets, verdict after 300.
        </p>
      )}
      {trial && !cards && !long && (
        <p className="mb-4 rounded-xl border border-amber-700/70 bg-amber-400/5 p-4 text-sm leading-relaxed text-amber-100">
          <strong>Paper test, not for tips.</strong> Fouls won at Bet365 only. His substitute counts too, as Bet365 pays. Every pick counts, grade C too. First look after 100 settled bets, full evaluation after 200.
        </p>
      )}
      <section aria-label="Result filters" className="mb-4 grid grid-cols-2 gap-2 lg:grid-cols-4">
        {!cards && <select aria-label="Which signals" className={control} value={stage} onChange={(e) => setStage(e.target.value as LoggedPick["stage"])}>
          <option value="official">Final signals</option><option value="expected">First list, before teams</option>
        </select>}
        {!cards && <select aria-label="Grade" className={control} value={grade} onChange={(e) => setGrade(e.target.value as typeof grade)}>
          <option value="AB">Grades A and B</option><option value="A">Grade A</option><option value="B">Grade B</option><option value="C">Grade C</option><option value="all">All grades</option>
        </select>}
        {!trial && <select aria-label="Market" className={control} value={market} onChange={(e) => setMarket(e.target.value)}>
          <option value="main">Main record</option><option value="boost">Bench Boost</option><option value="all">Everything together</option>
          {Object.entries(markets).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>}
        <select aria-label="Split by" className={control} value={split} onChange={(e) => setSplit(e.target.value as Split)}>
          {(!trial || long) && <option value="market">By market</option>}{!long && <option value="grade">{cards ? "By edge" : "By grade"}</option>}{(!trial || cards || long) && <option value="book">By bookmaker</option>}<option value="league">By league</option>
        </select>
      </section>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0">
          <div className="overflow-x-auto rounded-xl border border-slate-700">
            <table className="w-full text-sm">
              <caption className="sr-only">Results of these signals</caption>
              <thead className="bg-slate-900 text-xs text-slate-400">
                <tr>{["", "Settled", "ROI", "Profit", "Won / expected", "Likely range", "Waiting", "Void"].map((h, i) => (
                  <th key={h || "group"} scope="col" className={`whitespace-nowrap px-3 py-3 font-medium ${i ? "text-right" : "text-left"}`}>{h || <span className="sr-only">Group</span>}</th>
                ))}</tr>
              </thead>
              <tbody>
                <Line name="All" s={total} strong />
                {groups.map(([key, list]) => <Line key={key} name={key} s={sums(list)} />)}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs leading-relaxed text-slate-400">
            {market === "main" && "Main record: shots, shots on target and fouls on his own count, the bets our past tests covered. Tackles and Bench Boost are apart. "}
            One unit on each signal, {trial && !cards && !long ? "at Bet365's odds" : "at the best odds of every UK bookmaker we read"} when it was shown. A non-starter is void. The likely range appears after 30 matches.
            {split === "book" && " A signal with the same best odds at two bookmakers counts for both, so the rows add up to more than the total."}
            {total.held > 0 && ` ${total.held} held because the substitutions were unclear.`}
          </p>
        </div>
        <div className="rounded-xl border border-slate-700 bg-slate-900/50 px-4 pb-4">
          <ModelProfitChart history={playerHistory(picks)} name={name} />
        </div>
      </div>

      <h2 className="mb-2 mt-6 font-semibold">Every signal</h2>
      {picks.length === 0 ? (
        <p className="rounded-xl border border-slate-700 p-5 text-slate-300">
          {stage === "official" ? "No final signals yet. They come about an hour before kick-off, when teams are official." : "No signals here yet."}
        </p>
      ) : (
        <ul className="divide-y divide-slate-800 rounded-xl border border-slate-700">
          {picks.slice(0, shown).map((p) => (
            <li key={`${p.stage}${p.match}${p.player}${p.market}${p.boost}`} className="flex items-center justify-between gap-4 px-4 py-3 text-sm">
              <div className="min-w-0">
                <p className="font-medium text-white">{p.player}, {cards ? "to be booked" : `${p.line + 0.5}+ ${label(p.market).toLowerCase()}`}{p.boost && <span className="font-normal text-amber-200">, Bench Boost</span>}</p>
                <p className="mt-0.5 text-xs text-slate-400">{when(p.kickoff)}, {p.teams}. {cards ? `Fair ${(1 / p.chance).toFixed(2)}` : `Grade ${p.grade}`}, {p.odds.toFixed(2)} {p.books.join(", ")}, EV {signed(100 * p.ev, 0, "%")}</p>
              </div>
              <p className="shrink-0 text-right tabular-nums">
                {p.state === "settled" ? (
                  <><span className={`font-semibold ${tone(p.units)}`}>{p.units! > 0 ? "Won" : "Lost"} {signed(p.units!, 2, "u")}</span><span className="block text-xs text-slate-400">{cards ? (p.hit ? "Booked" : "Not booked") : `${trial ? "He and his substitute had" : "He had"} ${p.hit}`}</span></>
                ) : <span className="text-slate-400">{{ void: "Void", held: "On hold", waiting: "Waiting" }[p.state]}</span>}
              </p>
            </li>
          ))}
        </ul>
      )}
      {picks.length > shown && <button type="button" className={`${control} mt-3 sm:w-auto`} onClick={() => setShown(shown + 60)}>Show more</button>}
    </>
  );
}
