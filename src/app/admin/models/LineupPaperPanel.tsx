import "server-only";
import ModelProfitChart from "@/components/model-monitor/ModelProfitChart";
import type { ProfitHistory } from "@/lib/model-profit-history";
import { getSupabaseAdmin } from "@/lib/supabase-server";

const markets = [
  ["shots", "Team shots", "Team Shots v4"],
  ["sot", "Team shots on target", "SOT volume · research"],
  ["saves", "Goalkeeper saves", "GK Saves v1"],
] as const;
type Arm = {
  brier: number | null; log_loss: number | null; mae: number | null;
  wins: number; losses: number; voids: number; pending: number;
  settled_units: number; net_units: number; roi: number | null; profit_history?: ProfitHistory;
};
type Comparison = {
  paired_contracts: number; scored_matches: number; price_opportunities: number;
  base: Arm; candidate: Arm;
};
type Snapshot = { at: string; metrics: Record<string, Comparison> };

const decimal = (n: number | null, digits: number) => n === null ? "Pending" : n.toFixed(digits);
const roi = (n: number | null) => n === null ? "Pending" : `${(100 * n).toFixed(1)}%`;

function history(a: Arm): ProfitHistory {
  const h = a.profit_history;
  if (h && Array.isArray(h.days) && h.settled === a.wins + a.losses && Math.abs(h.profit - a.net_units) < 0.00001
      && h.days.reduce((n, d) => n + d.settled, 0) === h.settled
      && Math.abs((h.days.at(-1)?.cumulative ?? 0) - h.profit) < 0.00001) return h;
  return {days: [], settled: 0, profit: 0, omitted: 0, message: a.settled_units ?
    "Dated results could not be reconciled to the settled record." : "The curve begins with the first settled paper stake."};
}

function Market({ value: v, name, baseline }: { value: Comparison; name: string; baseline: string }) {
  const a = v.base, b = v.candidate;
  const rows = [
    ["Brier score", decimal(a.brier, 4), decimal(b.brier, 4)],
    ["Log loss", decimal(a.log_loss, 4), decimal(b.log_loss, 4)],
    ["Mean absolute error", decimal(a.mae, 2), decimal(b.mae, 2)],
    ["Wins / losses", `${a.wins} / ${a.losses}`, `${b.wins} / ${b.losses}`],
    ["Pending / void", `${a.pending} / ${a.voids}`, `${b.pending} / ${b.voids}`],
    ["Settled stake", `${a.settled_units}u`, `${b.settled_units}u`],
    ["Net paper P/L", `${a.net_units.toFixed(2)}u`, `${b.net_units.toFixed(2)}u`],
    ["Settled ROI", roi(a.roi), roi(b.roi)],
  ];
  return <article className="min-w-0 rounded-xl border border-slate-700 bg-slate-950/40 p-4">
    <h3 className="text-lg font-semibold text-white">{name}</h3>
    <p className="mt-1 text-xs leading-5 text-slate-400">{v.paired_contracts} paired lines · {v.scored_matches} scored matches · {v.price_opportunities} fresh odds opportunities</p>
    <table className="mt-4 w-full table-fixed text-left text-xs tabular-nums sm:text-sm">
      <caption className="sr-only">{name} paper accuracy and returns</caption>
      <thead className="text-slate-300"><tr><th scope="col" className="w-2/5 pb-2">Measure</th><th scope="col" className="pb-2 pr-1">{baseline}</th><th scope="col" className="pb-2 text-emerald-200">Lineup-adjusted</th></tr></thead>
      <tbody>{rows.map(([label,base,adjusted]) => <tr key={label} className="border-t border-slate-800"><th scope="row" className="py-1.5 pr-1 font-normal text-slate-400">{label}</th><td>{base}</td><td>{adjusted}</td></tr>)}</tbody>
    </table>
    {a.settled_units + b.settled_units > 0 ?
      <div className="grid gap-4 sm:grid-cols-2">{([[baseline,a],["Lineup-adjusted",b]] as const).map(([label,arm]) =>
        <div key={label} className="mt-3 min-w-0"><h4 className="text-xs font-semibold text-slate-300">{label}</h4>
          <ModelProfitChart name={`${name} · ${label}`} history={history(arm)} /></div>)}</div> :
      <p className="mt-4 border-t border-slate-700 pt-3 text-xs text-slate-400">The two cumulative P/L curves begin as each model settles its first paper stake.</p>}
  </article>;
}

export default async function LineupPaperPanel() {
  try {
    const result = await getSupabaseAdmin().storage.from("statshub-daily-private")
      .download("football-evidence-v1/lineup-counts-paper-v1/current.json");
    if (result.error || !result.data) throw new Error("Missing snapshot");
    const snapshot: Snapshot = JSON.parse(await result.data.text());
    if (!Number.isFinite(Date.parse(snapshot.at)) || !markets.every(([key]) => {
      const record = snapshot.metrics?.[key + "_first"];
      return record && [record.base, record.candidate].every(a => a &&
        [a.wins,a.losses,a.pending,a.voids,a.settled_units,a.net_units].every(Number.isFinite) &&
        [a.brier,a.log_loss,a.mae,a.roi].every(n => n === null || Number.isFinite(n)));
    })) throw new Error("Incomplete snapshot");
    const at = new Date(snapshot.at);
    return <section aria-label="Lineup adjustments versus the original models">
      <p className="text-sm leading-relaxed text-slate-300">Both versions price the same fixtures and lines. Lower Brier score, log loss and count error mean better forecasts. Returns use one paper unit per qualifying match and market at the recorded odds.</p>
      <p className="my-3 text-xs text-slate-400">Lifetime · first eligible lineup per line · updated {at.toLocaleString("en-GB",{timeZone:"Europe/London",dateStyle:"medium",timeStyle:"short"})} UK{Date.now()-at.getTime()>86400000 && <strong className="ml-2 text-amber-200">Snapshot over 24 hours old</strong>}</p>
      <div className="grid gap-3">{markets.map(([key,name,baseline]) => <Market key={key} value={snapshot.metrics[key+"_first"]} name={name} baseline={baseline} />)}</div>
    </section>;
  } catch {
    return <p className="text-sm text-amber-200">The private lineup comparison could not be loaded. Refresh Monitor to try again.</p>;
  }
}
