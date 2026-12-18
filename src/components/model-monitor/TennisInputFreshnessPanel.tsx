import { isProblem, type FreshnessReport } from "@/lib/tennis-input-freshness";

const when = (v: string | null) =>
  v && Number.isFinite(Date.parse(v))
    ? new Date(v).toLocaleString("en-GB", { timeZone: "Europe/London", dateStyle: "medium", timeStyle: "short" })
    : "Not uploaded yet";

const LABEL: Record<string, string> = {
  CURRENT: "Current", STALE: "Late", FAILED: "Failed", MISSING: "Missing",
  NO_WRITER: "No writer", GAP: "Gap", INVALID: "Invalid", PAUSED: "Paused (off-season)", FROZEN: "Frozen on purpose",
  WAITING: "Waiting for morning run",
};

/** Read-only: shows the daily tennis input check. Nothing here runs a job or changes a model. */
export default function TennisInputFreshnessPanel({ report }: { report: FreshnessReport | null }) {
  if (!report) {
    return <section className="mb-6 rounded-2xl border border-amber-700 p-5 text-sm text-amber-200">
      Tennis input freshness: no report yet. It appears after the first daily check.
    </section>;
  }
  const tables = Object.entries(report.dbNewest);
  return <details open={report.problems > 0 || undefined} className="mb-6 rounded-2xl border border-slate-700 bg-slate-900/40 p-5">
    <summary className="cursor-pointer list-none">
      <h2 className="inline text-lg font-semibold">Tennis input freshness</h2>
      <span className={`ml-3 text-sm ${report.problems ? "text-rose-300" : "text-emerald-300"}`}>
        {report.problems ? `${report.problems} need attention` : "All current"}
      </span>
      <span className="ml-3 text-xs text-slate-400">Checked {when(report.checkedAt)} UK</span>
    </summary>
    <div className="mt-4 overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="text-xs text-slate-400"><tr>
          <th className="py-2 pr-3">Input</th><th className="pr-3">Status</th><th className="pr-3">Last update (UK)</th>
          <th className="pr-3">Written by</th><th>Used by</th>
        </tr></thead>
        <tbody>{report.rows.map(r => <tr key={r.id} className="border-t border-slate-800 align-top">
          <td className="py-2 pr-3"><span className="font-medium text-slate-100">{r.label}</span>
            {r.detail && <span className="block text-xs text-slate-400">{r.detail}</span>}</td>
          <td className={`pr-3 ${isProblem(r.state) ? "text-rose-300" : r.state === "PAUSED" || r.state === "FROZEN" ? "text-slate-400" : r.state === "WAITING" ? "text-amber-300" : "text-emerald-300"}`}>{LABEL[r.state] ?? r.state}</td>
          <td className="pr-3 tabular-nums text-slate-300">{when(r.lastUpdate)}</td>
          <td className="pr-3 text-slate-300">{r.writer ?? "Nothing scheduled"}</td>
          <td className="text-slate-400">{r.tools.join(", ")}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {tables.length > 0 && <p className="mt-4 text-xs leading-relaxed text-slate-400">
      Newest row per pricing table (information only; most writers do not stamp a date):{" "}
      {tables.map(([t, v]) => `${t} ${v ? when(v) : "no date"}`).join(" · ")}
    </p>}
  </details>;
}
