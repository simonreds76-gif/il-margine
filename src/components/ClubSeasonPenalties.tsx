import Link from "next/link";
import { newsDate } from "@/lib/penalty-news";
import { seasonPenaltyOutcome, type SeasonPenalty } from "@/lib/club-season-penalties";

/** The season's league penalties, newest first. Facts only: they never change the order beside them. */
export default function ClubSeasonPenalties({ penalties, season }: { penalties: SeasonPenalty[]; season: string }) {
  const scored = penalties.filter(row => row.outcome === "scored").length;
  return <section aria-labelledby="season-penalties" className="mt-6 border-t border-slate-800 pt-5">
    <h2 id="season-penalties" className="text-base font-semibold text-white">League penalties {season}
      {penalties.length ? <span className="mt-0.5 block text-sm font-normal text-slate-400">{scored} scored from {penalties.length}</span> : null}</h2>
    {penalties.length ? <ol className="mt-3 divide-y divide-slate-800">{penalties.map((row, index) => {
      const good = row.outcome === "scored";
      const line = <><span aria-hidden="true" className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${good ? "bg-emerald-400/20 text-emerald-200" : "bg-rose-400/15 text-rose-200"}`}>{good ? "\u2713" : "\u2715"}</span>
        <span className="min-w-0 flex-1"><strong className="font-semibold text-slate-100">{row.player}</strong> <span className="text-slate-400">v {row.opponent}</span></span>
        <span className="shrink-0 text-right text-xs text-slate-400"><span className={good ? "text-emerald-200" : "text-rose-200"}>{seasonPenaltyOutcome[row.outcome] ?? "Taken"}</span><time dateTime={row.date} className="block">{newsDate(row.date)}</time></span></>;
      return <li key={`${row.date}-${index}`} className="text-sm">{row.slug
        ? <Link href={`/penalty-news/${row.slug}`} prefetch={false} className="flex min-h-12 items-center gap-3 py-2 hover:text-emerald-200">{line}</Link>
        : <span className="flex min-h-12 items-center gap-3 py-2">{line}</span>}</li>;
    })}</ol> : <p className="mt-2 text-sm text-slate-300">No league penalty taken yet this season.</p>}
  </section>;
}
