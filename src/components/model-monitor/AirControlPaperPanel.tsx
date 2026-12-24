import { betProfit, nextReview, PAPER_BUCKET, PAPER_PATH, readPaperReport, type PaperArm, type PaperBet, type PaperReport } from "@/lib/air-control-paper";
import { reportSelectionHistory } from "@/lib/model-profit-history";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import ModelProfitChart from "./ModelProfitChart";

const time = (s: string) => new Date(s).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/London" });
const signed = (n: number, unit: string, digits = 2) => `${n > 0 ? "+" : ""}${n.toFixed(digits)}${unit}`;
const tone = (n: number | null) => !n ? "text-white" : n > 0 ? "text-emerald-300" : "text-rose-300";
const words = { win: "Won", loss: "Lost", void: "Void", review: "Needs a look" };
const arms = [["first", "First odds", "Main record. The first Bet365 odds we hold once an eleven is known."], ["late", "Before kick-off", "Odds read in the last 3 hours, with the confirmed eleven."]] as const;

function Arm({ name, note, arm, bets }: { name: string; note: string; arm: PaperArm; bets: PaperBet[] }) {
  const entries = bets.map(b => ({ id: `${b.kickoff}|${b.match}|${b.player}`, start: b.kickoff, status: b.result ?? "pending", profit: betProfit(b) }));
  return <article className="min-w-0 rounded-2xl border border-slate-700 bg-slate-900/60 p-5">
    <h3 className="text-lg font-semibold text-white">{name}</h3><p className="mt-1 text-xs leading-5 text-slate-400">{note}</p>
    <dl className="mt-4 grid grid-cols-2 gap-4"><div><dt className="text-xs text-slate-400">ROI</dt><dd className={`mt-1 text-2xl font-semibold tabular-nums ${tone(arm.roi)}`}>{arm.roi === null ? "No result yet" : signed(arm.roi, "%", 1)}</dd></div>
      <div><dt className="text-xs text-slate-400">Profit</dt><dd className={`mt-1 text-2xl font-semibold tabular-nums ${tone(arm.profit)}`}>{signed(arm.profit, "u")}</dd></div>
      <div><dt className="text-xs text-slate-400">Won / lost</dt><dd className="mt-1 tabular-nums">{arm.wins} / {arm.losses} <span className="text-xs text-slate-400">model expected {arm.expected_wins.toFixed(1)} wins</span></dd></div>
      <div><dt className="text-xs text-slate-400">Waiting / void</dt><dd className="mt-1 tabular-nums">{arm.pending} / {arm.voids}</dd></div></dl>
    {arm.overdue + arm.review > 0 && <p className="mt-3 text-xs text-amber-200">{arm.overdue} overdue, {arm.review} with a changed result.</p>}
    <ModelProfitChart name={`Air Control, ${name}`} history={reportSelectionHistory(entries, { settled: arm.settled, profit: arm.profit })} />
    <p className="mt-3 text-xs leading-5 text-slate-400">{arm.forecasts} players priced. {arm.scored > 0 ? <>Of {arm.scored} settled, {arm.hits} had a headed shot on target; the model expected {arm.expected_hits.toFixed(1)}. Log loss {arm.log_loss?.toFixed(4) ?? "not ready"}, Bet365 without its margin {arm.bet365_log_loss?.toFixed(4) ?? "not ready"} (lower is better).</> : "None settled yet."}</p>
  </article>;
}

export function AirControlPaper({ report, now }: { report: PaperReport; now: number }) {
  const { rule } = report, review = nextReview(report), old = now - Date.parse(report.at) > 6 * 3600000;
  return <section aria-label="Air Control paper record">
    <p className="text-sm leading-relaxed text-slate-300">The Air Control model against Bet365&rsquo;s 1+ headed shot on target odds. Paper only, 1u a bet. It replaced Skyline v1 on {time(report.started).split(",")[0]}.</p>
    <p className={`my-3 text-xs ${old ? "text-amber-200" : "text-slate-400"}`}>Updated {time(report.at)} UK{old && ", later than expected"}. {review ? `Next proper look at ${review} settled bets. One winner can swing the ROI until then.` : "Ready for a full review."}</p>
    <div className="grid gap-4 md:grid-cols-2">{arms.map(([key, name, note]) => <Arm key={key} name={name} note={note} arm={report.arms[key]} bets={report.bets.filter(b => b.arm === key)} />)}</div>
    <details className="mt-4 rounded-xl border border-slate-700 p-4"><summary className="cursor-pointer text-sm font-medium">Bets ({report.bets_total})</summary>
      {report.bets.length ? <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[640px] text-left text-sm"><thead className="text-xs text-slate-400"><tr><th className="py-2 pr-3 font-medium">Kick-off</th><th className="pr-3 font-medium">Player</th><th className="pr-3 font-medium">Record</th><th className="pr-3 text-right font-medium">Bet365</th><th className="pr-3 text-right font-medium">Fair</th><th className="pr-3 text-right font-medium">EV</th><th className="text-right font-medium">Result</th></tr></thead>
        <tbody>{report.bets.map(b => <tr key={`${b.arm}|${b.kickoff}|${b.match}|${b.player}`} className="border-t border-slate-800"><td className="whitespace-nowrap py-2 pr-3 text-slate-400">{time(b.kickoff)}</td><td className="pr-3">{b.player}<span className="block text-xs text-slate-400">{b.match}</span></td><td className="pr-3 text-xs text-slate-400">{b.arm === "first" ? "First odds" : "Before kick-off"}</td>
          <td className="pr-3 text-right tabular-nums">{b.odds.toFixed(2)}</td><td className="pr-3 text-right tabular-nums">{(1 / b.p).toFixed(2)}</td><td className="pr-3 text-right tabular-nums">{signed((b.p * b.odds - 1) * 100, "%", 0)}</td><td className={`text-right tabular-nums ${tone(betProfit(b))}`}>{b.result ? words[b.result] : "Waiting"}{betProfit(b) !== null && <span className="block text-xs">{signed(betProfit(b)!, "u")}</span>}</td></tr>)}</tbody></table></div>
        : <p className="mt-3 text-sm text-slate-400">No bets yet.</p>}</details>
    <p className="mt-3 text-xs leading-5 text-slate-400">Rule, fixed from the start: chance at least {rule.chance * 100}%, EV at least {rule.ev * 100}%, odds {rule.low.toFixed(2)} to {rule.high.toFixed(2)}, expected minutes at least {rule.minutes}. A player who does not start is void. The substitute rule is not counted.</p>
  </section>;
}

export default async function AirControlPaperPanel() {
  let report: PaperReport | null = null;
  try {
    const { data } = await getSupabaseAdmin().storage.from(PAPER_BUCKET).download(PAPER_PATH);
    report = data ? readPaperReport(JSON.parse(await data.text())) : null;
  } catch { report = null; }
  return report ? <AirControlPaper report={report} now={new Date().getTime()} /> : <p className="text-sm text-amber-200">The Air Control paper record could not be loaded. Refresh Monitor to try again.</p>;
}
