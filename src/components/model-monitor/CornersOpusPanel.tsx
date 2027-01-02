import { openBets, type CornerBet, type CornersOpus } from "@/lib/corners-opus-report";

const time = (s: string) => new Date(s).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/London" });
const signed = (n: number, digits: number, unit: string) => `${n > 0 ? "+" : ""}${n.toFixed(digits)}${unit}`;
const ev = (b: CornerBet) => signed((b.best * b.p - 1) * 100, 0, "%");
const words = { open: "Waiting", won: "Won", lost: "Lost", void: "Void" };
const tone = { open: "text-slate-300", won: "text-emerald-300", lost: "text-rose-300", void: "text-slate-400" };
const scopes: Record<string, string> = { match: "Match corners", home: "Home team corners", away: "Away team corners" };
const later = (n: number | null) => n === null ? "No read yet" : n === 0 ? "Gone" : n.toFixed(2);

/** Every bet of Corners Opus 5.6. Its figures and graph are on the model card above. */
export default function CornersOpusPanel({ report }: { report: CornersOpus }) {
  const open = openBets(report), done = report.bets.filter(b => b.state !== "open"), accuracy = Object.entries(report.accuracy).filter(([k]) => scopes[k]);
  return <section id="corners-opus-bets" className="mt-5 scroll-mt-24 rounded-2xl border border-slate-700 bg-slate-900/60 p-4 sm:p-5">
    <h3 className="text-lg font-semibold text-white">Corners Opus 5.6: bets</h3>
    <p className="mt-1 text-xs leading-5 text-slate-400">Paper only, 1u a bet. Each new bet also goes to your private Telegram. First look at 100 settled bets, verdict at 300. Updated {time(report.at)} UK.</p>
    {report.unknown_clubs.length > 0 && <p className="mt-3 text-sm text-amber-200">Clubs not linked yet, their matches are left out: {report.unknown_clubs.join(", ")}.</p>}
    <h4 className="mt-4 text-sm font-semibold text-emerald-200">Waiting ({open.length})</h4>
    {open.length ? <ul className="mt-1">{open.map(b => <li key={`${b.match}|${b.kickoff}`} className="flex items-start justify-between gap-3 border-t border-slate-800 py-2.5 text-sm">
      <div className="min-w-0"><p className="font-medium text-white">{b.bet}</p><p className="mt-0.5 text-xs text-slate-400">{b.match}, {b.competition}</p><p className="mt-0.5 text-xs text-slate-400">{time(b.kickoff)}. {b.label}, read {time(b.taken)}</p></div>
      <div className="shrink-0 text-right tabular-nums"><p className="font-semibold">{b.best.toFixed(2)} {b.best_book}</p>{b.best_book !== "Bet365" && <p className="mt-0.5 text-xs text-slate-400">Bet365 {b.odds.toFixed(2)}</p>}<p className="mt-0.5 text-xs text-slate-400">fair {(1 / b.p).toFixed(2)}, EV {ev(b)}</p></div></li>)}</ul>
      : <p className="mt-2 text-sm text-slate-300">No bets waiting. New ones come with the next Bet365 reads.</p>}
    {done.length > 0 && <details className="mt-4 rounded-xl border border-slate-700 p-4"><summary className="cursor-pointer text-sm font-medium">Results ({done.length})</summary>
      <div className="mt-3 max-h-[32rem] overflow-auto"><table className="w-full min-w-[640px] text-left text-sm text-slate-200"><thead className="sticky top-0 bg-slate-900 text-xs text-slate-400"><tr>{["Kick-off", "Bet"].map(h => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}{["Bet365", "Best", "An hour later", "Last seen", "Fair", "Result"].map(h => <th key={h} className="pr-3 text-right font-medium">{h}</th>)}</tr></thead>
        <tbody>{done.map(b => <tr key={`${b.match}|${b.kickoff}`} className="border-t border-slate-800"><td className="whitespace-nowrap py-2 pr-3 text-slate-400">{time(b.kickoff)}</td><td className="pr-3">{b.bet}<span className="block text-xs text-slate-400">{b.match}</span></td>
          <td className="pr-3 text-right tabular-nums">{b.odds.toFixed(2)}</td><td className="pr-3 text-right tabular-nums">{b.best.toFixed(2)}<span className="block text-xs text-slate-400">{b.best_book}</span></td><td className="pr-3 text-right tabular-nums text-slate-400">{later(b.later)}</td><td className="pr-3 text-right tabular-nums text-slate-400">{later(b.last)}</td><td className="pr-3 text-right tabular-nums">{(1 / b.p).toFixed(2)}</td>
          <td className={`pr-3 text-right tabular-nums ${tone[b.state]}`}>{words[b.state]}{b.count !== null && <span className="text-xs text-slate-400"> with {b.count}</span>}{b.units !== null && b.state !== "void" && <span className="block text-xs">{signed(b.units, 2, "u")}</span>}</td></tr>)}</tbody></table></div></details>}
    {accuracy.length > 0 && <p className="mt-4 text-xs leading-5 text-slate-400">Accuracy on every line, lower is better: {accuracy.map(([k, a]) => `${scopes[k]} ${a.model.toFixed(4)} v Bet365 ${a.bet365.toFixed(4)} (${a.matches} matches)`).join("; ")}.</p>}
  </section>;
}
