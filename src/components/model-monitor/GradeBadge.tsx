import { gradeRules, type Graded } from "@/lib/model-grade";

const tones = { A: "border-emerald-400/60 bg-emerald-400/15 text-emerald-200", B: "border-sky-400/50 bg-sky-400/10 text-sky-200", C: "border-slate-500 bg-slate-800 text-slate-200", D: "border-rose-400/50 bg-rose-400/10 text-rose-200" };

export default function GradeBadge({ graded }: { graded: Graded | null }) {
  return graded && <span title={graded.why} className={`whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-semibold ${tones[graded.grade]}`}>Grade {graded.grade}</span>;
}

export function GradeRules() {
  return <details className="mb-4 rounded-xl border border-slate-700/70 bg-slate-900/40 px-4 py-3 text-sm">
    <summary className="cursor-pointer text-slate-200 focus-visible:outline focus-visible:outline-emerald-300">What the grades mean</summary>
    <dl className="mt-3 space-y-2">{gradeRules.map(([grade, text]) => <div key={grade} className="flex items-start gap-3"><dt><GradeBadge graded={{ grade, why: text }} /></dt><dd className="text-slate-300">{text}</dd></div>)}</dl>
    <p className="mt-3 text-xs leading-5 text-slate-400">The grade comes from the live record and moves by itself after every result. It is reviewed once a month and changes no stake, tip or model. The likely range treats each day as one result.</p>
  </details>;
}
