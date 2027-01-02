import { compactHistory } from "@/lib/model-profit-history";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { betsTitle, modelWarning, newBets, progress, readReport, REPORT_BUCKET, REPORT_PATH, type Bet2027, type Model2027, type Record2027, type Report2027 } from "@/lib/tennis-2027-report";
import { modelGrade } from "@/lib/model-grade";
import GradeBadge from "./GradeBadge";
import ModelProfitChart from "./ModelProfitChart";

const time = (s: string) => new Date(s).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/London" });
const shown = (n: number, digits: number) => Number(n.toFixed(digits)) || 0;
const signed = (n: number, unit: string, digits: number) => `${shown(n, digits) > 0 ? "+" : ""}${shown(n, digits).toFixed(digits)}${unit}`;
const tone = (n: number | null) => !n ? "text-white" : n > 0 ? "text-emerald-300" : "text-rose-300";
const words = { win: "Won", loss: "Lost", void: "Void", pending: "Waiting", other: "Left out" };
const count = (records: Record2027[]) => records.reduce((sum, r) => sum + r.bets, 0);
const verdicts: Record<string, string> = { "RUNNING": "Running", "READY FOR USER REVIEW": "Ready for your review", "KEEP PAPER": "Keep on paper", "REJECT FOR THIS USE": "Rejected", "INCONCLUSIVE: NO CHANGE": "Not clear, no change" };

function Card({ model, r }: { model: Model2027; r: Record2027 }) {
  const live = r.kind === "live", target = progress(r);
  return <article className="min-w-0 rounded-2xl border border-slate-700 bg-slate-900/60 p-5">
    <div className="flex flex-wrap items-start justify-between gap-2"><h4 className="font-semibold text-white">{r.label}</h4>{live && <div className="flex items-center gap-2">{r.word && <span className="rounded-full border border-slate-700 px-2 py-1 text-[11px] text-slate-300">{verdicts[r.word] ?? r.word}</span>}<GradeBadge graded={modelGrade({ settled: r.settled, profit: r.profit, stake: r.settled, days: r.days })} /></div>}</div>
    {r.note && <p className="mt-1 text-xs leading-5 text-slate-400">{r.note}</p>}
    <dl className="mt-4 grid grid-cols-2 gap-4"><div><dt className="text-xs text-slate-400">ROI</dt><dd className={`mt-1 text-2xl font-semibold tabular-nums ${tone(r.roi === null ? null : shown(r.roi, 1))}`}>{r.roi === null ? "No result yet" : signed(r.roi, "%", 1)}</dd></div>
      <div><dt className="text-xs text-slate-400">Profit</dt><dd className={`mt-1 text-2xl font-semibold tabular-nums ${tone(shown(r.profit, 1))}`}>{signed(r.profit, "u", 1)}</dd></div>
      <div><dt className="text-xs text-slate-400">Won / lost</dt><dd className="mt-1 tabular-nums">{r.wins} / {r.losses}{r.expected_wins !== null && r.settled > 0 && <span className="block text-xs text-slate-400">model expected {r.expected_wins.toFixed(1)} wins</span>}</dd></div>
      {live ? <div><dt className="text-xs text-slate-400">Waiting / void</dt><dd className="mt-1 tabular-nums">{r.pending} / {r.void}</dd></div>
        : <div><dt className="text-xs text-slate-400">Likely range</dt><dd className="mt-1 tabular-nums">{r.range ? `${signed(r.range[0], "%", 1)} to ${signed(r.range[1], "%", 1)}` : "Not worked out"}</dd></div>}</dl>
    {target && <p className="mt-3 text-xs leading-5 text-slate-300">{target}</p>}
    {r.days.length > 0 || live ? <ModelProfitChart name={`${model.name}, ${r.label}, ${live ? "2027" : "past test"}`} history={compactHistory({ days: r.days, settled: r.settled, profit: r.profit, omitted: 0, note: live ? "Paper bets, 1u each. Waiting and void bets are not in it." : "Past test on odds already seen." }, { settled: r.settled, profit: r.profit })} />
      : <p className="mt-4 border-t border-slate-700/60 pt-3 text-xs text-slate-400">No graph for this test.</p>}
  </article>;
}

function Table({ bets }: { bets: Bet2027[] }) {
  return <div className="mt-3 max-h-[32rem] overflow-auto"><table className="w-full min-w-[680px] text-left text-sm"><thead className="sticky top-0 bg-slate-900 text-xs text-slate-400"><tr>{["Start", "Bet", "Record"].map(h => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}{["Odds", "Later odds", "Fair", "EV", "Result"].map(h => <th key={h} className="pr-3 text-right font-medium">{h}</th>)}</tr></thead>
    <tbody>{bets.map(b => <tr key={`${b.record}|${b.start}|${b.match}|${b.pick}`} className="border-t border-slate-800"><td className="whitespace-nowrap py-2 pr-3 text-slate-400">{time(b.start)}</td><td className="pr-3">{b.pick}<span className="block text-xs text-slate-400">{b.match}</span></td><td className="pr-3 text-xs text-slate-400">{b.label}</td>
      <td className="pr-3 text-right tabular-nums">{b.odds.toFixed(2)}</td><td className="pr-3 text-right tabular-nums text-slate-400">{b.later === null ? "None" : b.later.toFixed(2)}</td><td className="pr-3 text-right tabular-nums">{(1 / b.chance).toFixed(2)}</td><td className="pr-3 text-right tabular-nums">{signed((b.chance * b.odds - 1) * 100, "%", 0)}</td>
      <td className={`pr-3 text-right tabular-nums ${b.status === "win" || b.status === "loss" ? tone(b.profit) : "text-slate-400"}`}>{words[b.status]}{b.count !== null && <span className="text-xs text-slate-400"> with {b.count}</span>}{(b.status === "win" || b.status === "loss") && b.profit !== null && <span className="block text-xs">{signed(b.profit, "u", 2)}</span>}</td></tr>)}</tbody></table></div>;
}

function Bets({ bets, all }: { bets: Bet2027[]; all: number }) {
  if (!bets.length) return null;
  return <details className="mt-4 rounded-xl border border-slate-700 p-4"><summary className="cursor-pointer text-sm font-medium">{betsTitle("2027 bets", bets.length, all)}</summary><Table bets={[...bets].sort((a, b) => Date.parse(b.start) - Date.parse(a.start))} /></details>;
}

export function Tennis2027({ report, now }: { report: Report2027; now: number }) {
  const old = now - Date.parse(report.at) > 30 * 3600000, begun = now >= Date.parse(report.starts), fresh = newBets(report, now);
  return <section aria-label="2027 tennis models">
    <p className="text-sm leading-relaxed text-slate-300">The six new tennis models for 2027. Paper only: 1u a bet, no real stakes, no alerts. The 2027 record and the past tests are never added together.</p>
    <p className={`my-3 text-xs ${old ? "text-amber-200" : "text-slate-400"}`}>Updated {time(report.at)} UK{old && ", later than expected"}. {!begun && "The first bets come with the first matches of 2027, qualifying rounds included."}</p>
    <section aria-label="New bets" className="mb-4 rounded-xl border border-emerald-400/30 bg-slate-900/60 p-4">
      <h3 className="font-semibold text-white">New bets: AD1 and H2</h3>
      <p className="mt-1 text-xs leading-5 text-slate-400">Bets waiting for a result, and bets found in the last 24 hours. The other models&apos; bets are in their own sections.</p>
      {fresh.length ? <ul className="mt-3 max-h-[32rem] overflow-y-auto">{fresh.map(b => <li key={`${b.record}|${b.start}|${b.match}|${b.pick}`} className="flex items-start justify-between gap-3 border-t border-slate-800 py-2.5 text-sm">
        <div className="min-w-0"><p><strong className="mr-2 text-emerald-200">{report.models.find(m => m.id === b.model)?.name}</strong>{b.pick}</p><p className="mt-0.5 text-xs text-slate-400">{b.match}</p><p className="mt-0.5 text-xs text-slate-400">{time(b.start)}, {b.label}</p></div>
        <div className="shrink-0 text-right tabular-nums"><p className="font-semibold">{b.odds.toFixed(2)}</p><p className="mt-0.5 text-xs text-slate-400">fair {(1 / b.chance).toFixed(2)}, EV {signed((b.chance * b.odds - 1) * 100, "%", 0)}</p>
          <p className={`mt-0.5 text-xs ${b.status === "win" || b.status === "loss" ? tone(b.profit) : "text-slate-300"}`}>{words[b.status]}{(b.status === "win" || b.status === "loss") && b.profit !== null && ` ${signed(b.profit, "u", 2)}`}</p></div></li>)}</ul> : <p className="mt-3 text-sm text-slate-300">{begun ? "No new bets right now." : "None yet. The first ones come from 4 January."}</p>}
    </section>
    <div className="space-y-3">{report.models.map((m, i) => {
      const live = m.records.filter(r => r.kind === "live"), past = m.records.filter(r => r.kind === "past"), warning = modelWarning(m, now), mine = report.bets.filter(b => b.model === m.id);
      return <details key={m.id} id={`model-2027-${m.id}`} open={i === 0 || undefined} className="group/model scroll-mt-24 rounded-xl border border-slate-700/80 bg-slate-950/40">
        <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 focus-visible:outline focus-visible:outline-emerald-300 [&::-webkit-details-marker]:hidden"><span className="min-w-0"><strong className="text-white">{m.name}</strong><span className="ml-2 text-sm text-slate-300">{m.what}</span></span>
          <span className="flex shrink-0 items-center gap-3">{warning && <span className="text-xs text-amber-200">Needs a look</span>}<span aria-hidden="true" className="text-lg text-emerald-200 transition-transform group-open/model:rotate-90">›</span></span></summary>
        <div className="border-t border-slate-700/70 p-4">
          {m.note && <p className="text-sm leading-relaxed text-slate-300">{m.note}</p>}
          <p className={`mt-1 text-xs ${warning ? "text-amber-200" : "text-slate-400"}`}>{warning ?? `Last forecast run ${time(m.forecast!.checked_at)} UK, ${m.forecast!.listed_matches ?? 0} listed matches.`}</p>
          <h3 className="mb-2 mt-4 text-sm font-semibold text-emerald-200">2027 paper record</h3>
          {live.length ? <div className="grid gap-4 md:grid-cols-2">{live.map(r => <Card key={r.id} model={m} r={r} />)}</div> : <p className="text-sm text-slate-400">Forecasts are saved. Results are not shown here yet.</p>}
          <Bets bets={mine} all={count(live)} />
          {past.length > 0 && <><h3 className="mb-2 mt-6 text-sm font-semibold text-slate-200">Past tests</h3><p className="mb-3 text-xs text-slate-400">On odds from before the model went on paper. A guide, not proof.</p><div className="grid gap-4 md:grid-cols-2">{past.map(r => <Card key={r.id} model={m} r={r} />)}</div></>}
        </div></details>;
    })}</div>
  </section>;
}

export default async function Tennis2027Panel() {
  let report: Report2027 | null = null;
  try {
    const { data } = await getSupabaseAdmin().storage.from(REPORT_BUCKET).download(REPORT_PATH);
    report = data ? readReport(JSON.parse(await data.text())) : null;
  } catch { report = null; }
  return report ? <Tennis2027 report={report} now={new Date().getTime()} /> : <p className="text-sm text-amber-200">The 2027 tennis report is not there yet. It is saved by the PC after each tennis run.</p>;
}
