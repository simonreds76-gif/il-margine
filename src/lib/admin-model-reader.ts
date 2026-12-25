import "server-only";
import { isAdminSession } from "@/lib/admin-auth";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { propsBreakdowns, footballModel } from "@/lib/monitor-breakdowns";
import { readTeamShotsLiveFile } from "@/lib/team-shots-live-files";
import { goalkeeperBookRoi, type GoalkeeperComparison } from "@/lib/goalkeeper-book-roi";
import { parseMonitorCsv } from "@/lib/monitor-csv";
import { modelRows, obj, savedSelections } from "@/lib/admin-model-summary";
import { footballPaperModels, lineRoleSplit, withoutRetired } from "@/lib/admin-football-models";
import { compactHistory, reconciledHistory, type ProfitHistory } from "@/lib/model-profit-history";
import { playerModels, readPlayerRecord } from "@/lib/player-props-record";
import { parseFreshness } from "@/lib/tennis-input-freshness";

/** Authenticated, read-only, compact hosted queries. Canonical football reader reused; no background refresh or model execution. */
export async function readAdminModels() {
  if (!await isAdminSession()) throw new Error("Unauthorized");
  const read = async (key: string, select: string) => {
    try {
      const { data, error } = await getSupabaseAdmin().from("goalscorer_live_snapshot")
        .select(select).eq("snapshot_key", key).abortSignal(AbortSignal.timeout(8000)).maybeSingle();
      return error ? null : obj(data);
    } catch { return null; }
  };
  const [freshness, tennis, football, gkLedger, gkReport, countsRaw, v1Quotes, fableQuotes, ...paper] = await Promise.all([
    read("tennis_input_freshness_v1", "payload"),
    read("tennis_evidence_v1", 'generated_at:payload->>generated_at,sections:payload->sections,props_ledger:payload->admin_files->>"props-record",histories:payload->admin_profit_histories,active:payload->admin_active_models'),
    read("corners_state", 'generated_at:payload->>generated_at,report:payload->files->"data/football-form/weekly-research-report.json"'),
    readTeamShotsLiveFile("data/goalkeeper-saves/gk-saves-v1-shadow-signals.csv").catch(() => null),
    readTeamShotsLiveFile("data/goalkeeper-saves/gk-saves-v1-shadow-report.json").catch(() => null),
    readTeamShotsLiveFile("data/football-form/football-counts-vnext-gate.json").catch(() => null),
    readTeamShotsLiveFile("data/goalkeeper-saves/gk-saves-v1-pre-signal-quotes.json").catch(() => null),
    readTeamShotsLiveFile("data/goalkeeper-saves/gk-saves-fable-pre-signal-quotes.json").catch(() => null),
    ...footballPaperModels.flatMap(m => [readTeamShotsLiveFile(m.status).catch(() => null), readTeamShotsLiveFile(m.ledger).catch(() => null)]),
  ]);
  let report: unknown = null;
  try {
    const content = obj(football?.report).content;
    if (typeof content === "string") report = JSON.parse(content);
  } catch { /* Display unavailable; never invent a zero record. */ }
  let keeper: Record<string, unknown> = {};
  try { keeper = obj(JSON.parse(gkReport || "{}")); } catch { /* Keep existing summary on an unavailable source. */ }
  const parse = (raw: string | null) => { try { return obj(JSON.parse(raw || "{}")); } catch { return {}; } };
  const counts = parse(countsRaw);
  const quoteSignals = (raw: string | null, model: GoalkeeperComparison["model"]) => {
    const snapshot = parse(raw) as Partial<GoalkeeperComparison>;
    return snapshot.version === 1 && snapshot.model === model ? snapshot.signals : undefined;
  };
  const fableLedger = paper[2 * footballPaperModels.findIndex(model => model.id === "gk_fable") + 1];
  const goalkeeperRoi = [
    { label: "Goalkeeper Saves v1", ...goalkeeperBookRoi("v1", parseMonitorCsv(gkLedger), quoteSignals(v1Quotes, "v1")) },
    { label: "GK Saves Fable 5.2", ...goalkeeperBookRoi("fable", parseMonitorCsv(fableLedger), quoteSignals(fableQuotes, "fable")) },
  ];
  const rows = withoutRetired(modelRows(tennis?.sections, report)).filter(r => !r.id.startsWith("props-"));
  const gk = rows.find(r=>r.id==="gk"), evidence=obj(keeper.evidence);
  if (gk && typeof evidence.settled==="number" && typeof evidence.pnl_units==="number") {
    gk.settled=evidence.settled; gk.profit=evidence.pnl_units;
    gk.roi=typeof evidence.roi==="number" ? evidence.roi*100 : null;
    gk.pending=typeof evidence.pending==="number" ? evidence.pending : null;
    gk.date=typeof keeper.generated_at==="string" ? keeper.generated_at : gk.date;
    const quoteReviews=typeof evidence.quote_quarantined==="number" ? evidence.quote_quarantined : 0;
    gk.note=`Canonical scheduled goalkeeper record. ${quoteReviews>0?`${quoteReviews} captured quotes held for review. `:''}Disputed quotes, duplicates and voids excluded from settled betting profit.`;
  }
  const histories: Record<string, ProfitHistory> = {};
  for (const r of rows.filter(r=>["strict","volume_200","challenger","spread_v1","provisional_hard","provisional_expansion","astra"].includes(r.id))) {
    histories[r.id]=compactHistory(obj(tennis?.histories)[r.id],r);
  }
  if (gk) histories.gk = reconciledHistory(gkLedger, "gk", gk);
  footballPaperModels.forEach((m, i) => {
    const statusRaw = paper[2 * i], ledger = paper[2 * i + 1];
    if (!statusRaw) return; // A model that has not run yet has no card; never invent a zero record.
    const status = parse(statusRaw);
    const fresh = footballModel(m.id, m.name, status.prospective, status.generated_at, ledger, m.note);
    fresh.row.lines = lineRoleSplit(status.prospective);
    rows.push(fresh.row);
    histories[m.id] = fresh.history;
  });
  // The player signals keep their own record. No file yet means no card; a broken one is named, never shown as zero.
  let playerProblem = false;
  try {
    const file = await getSupabaseAdmin().storage.from("statshub-daily-private").download("football-evidence-v1/player-picks-v1/record.json");
    if (file.data) for (const m of playerModels(readPlayerRecord(await file.data.text()))) { rows.push(m.row); histories[m.row.id] = m.history; }
  } catch { playerProblem = true; }
  const props = rows.find(r => r.id === "props");
  if (props) {
    histories.props = reconciledHistory(tennis?.props_ledger, "props-record", props);
    const breakdown = propsBreakdowns(tennis?.props_ledger, props);
    rows.push(...breakdown.rows); Object.assign(histories, breakdown.histories);
  }
  for (const r of rows.filter(r => ["tennis_hardcourt_scout", "tennis_astrissimo", "tennis_indoor_paper", "tennis_indoor_expansion"].includes(r.id))) {
    histories[r.id] = reconciledHistory(obj(obj(tennis?.sections)[r.id]).selections, r.id, r);
  }
  const active = obj(tennis?.active);
  for (const raw of Array.isArray(active.rows) ? active.rows : []) {
    const r = obj(raw);
    if (typeof r.id !== "string" || typeof r.name !== "string" || rows.some(x=>x.id===r.id)) continue;
    const normalized = {...r, group: typeof r.group === "string" ? r.group : "Tennis research"} as unknown as import("./admin-model-summary").ModelRow;
    rows.push(normalized);
    const h = obj(r.history);
    histories[r.id] = typeof h.message === "string" ? {days:[],settled:0,profit:0,omitted:0,message:h.message} : compactHistory(h, normalized);
  }
  // Probability diagnostics remain specific to each registered cohort.
  const sections=obj(tennis?.sections);
  for(const r of rows) {
    const source=obj(sections[r.id]);
    if(!r.calibration) r.calibration=obj(obj(source.paired_scores).model ?? obj(source.paired_accuracy).model ?? obj(source.paired_accuracy).baseline);
    if(typeof source.overdue === "number")r.overdue=source.overdue;
    if(typeof source.settled_fixtures === "number")r.fixtures=source.settled_fixtures;
    if(typeof obj(source.capture).checked_at === "string")r.capture_at=String(obj(source.capture).checked_at);
  }
  return { rows, histories, goalkeeperRoi, inputFreshness: parseFreshness(freshness?.payload), activeAvailable:Array.isArray(active.rows), activeWarnings:[...(playerProblem?["Player props"]:[]), ...(Array.isArray(active.errors)?active.errors.map(e=>String(obj(e).family)):[]), ...(Array.isArray(active.unrepresented_running)?active.unrepresented_running.map(String):[])], selections: savedSelections(tennis?.sections), sisal5050: obj(tennis?.sections).tennis_sisal_5050, breakpointC: obj(tennis?.sections).tennis_breakpoint_c, matchShape: obj(tennis?.sections).tennis_match_shape,
    sources: [{name: "Tennis snapshot", date: tennis?.generated_at, available: !!tennis?.sections},
      {name: "Football capture", date: counts.generated_at, available: !!countsRaw},
      {name: "Weekly football review", date: obj(report).generated_at, available: !!report}], checkedAt: Date.now() };
}
