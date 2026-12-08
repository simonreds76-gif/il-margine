import { notFound } from "next/navigation";
import ShotsCalibrationPanel from "@/components/model-monitor/ShotsCalibrationPanel";
import FootballVnextShadowPanel, { type FootballVnextGate } from "@/components/model-monitor/FootballVnextShadowPanel";
import { parseMonitorCsv } from "@/lib/monitor-csv";
import {
  inspectTeamShotsLiveSource,
  readTeamShotsLiveFile,
  readTeamShotsLiveJson,
} from "@/lib/team-shots-live-files";
import { FootballLaneNav, HeroCard, MODEL_MONITOR_ENABLED, MonitorNav } from "../shared";

export const dynamic = "force-dynamic";

type GatePayload = {
  generated_at?: string;
  team_shots_v4?: FootballVnextGate;
};

const LEDGER_PATH = "data/football-form/team-shots-v4-shadow-clv.csv";

export default async function TeamShotsMonitorPage() {
  if (!MODEL_MONITOR_ENABLED) notFound();

  const [ledgerCsv, candidatesCsv, gate, source, fableLedger, fableCandidates, fableStatus] = await Promise.all([
    readTeamShotsLiveFile(LEDGER_PATH),
    readTeamShotsLiveFile("data/football-form/football-counts-vnext-candidates.csv"),
    readTeamShotsLiveJson<GatePayload>("data/football-form/football-counts-vnext-gate.json"),
    inspectTeamShotsLiveSource(LEDGER_PATH),
    readTeamShotsLiveFile("data/football-form/shots-fable-shadow.csv"),
    readTeamShotsLiveFile("data/football-form/shots-fable-candidates.csv"),
    readTeamShotsLiveJson<FootballVnextGate & { generated_at?: string }>("data/football-form/shots-fable-status.json"),
  ]);

  return (
    <div className="min-h-screen bg-[#080d16] px-3 py-6 text-slate-200 sm:px-6 sm:py-10">
      <main className="mx-auto flex max-w-7xl flex-col gap-4">
        <MonitorNav current="team-shots" />
        <FootballLaneNav current="team-shots" />
        <HeroCard title="Shots Fable 5.2" eyebrow="Current model">
          <span className="text-slate-300">Team total shots, tracked from 7 December 2026: 1u paper on the most even Bet365 line when the model edge is 5% or more. Real stake is zero.</span>{" "}
          <span className="text-slate-500">The older model is folded away below with its record.</span>
        </HeroCard>
        <FootballVnextShadowPanel
          title="Shots Fable 5.2"
          model="team_shots_v4"
          rows={parseMonitorCsv(fableLedger)}
          candidates={parseMonitorCsv(fableCandidates)}
          gate={fableStatus}
          source={{ source: source.source, generatedAt: fableStatus?.generated_at }}
        />
        <details className="rounded-2xl border border-slate-800 p-4 sm:p-5">
          <summary className="cursor-pointer font-semibold text-slate-300">Old model | Team Shots v4 (replaced 7 December 2026)</summary>
          <div className="mt-4 flex flex-col gap-4">
        <ShotsCalibrationPanel />
        <HeroCard title="Team Shots v4" eyebrow="Replaced 7 December 2026">
          <span className="text-slate-300">One registered research selection per fixture, including matchday 1-3 rows.</span>{" "}
          <span className="text-slate-500">Results, total staked, P/L and ROI stay visible while promotion remains gated.</span>
        </HeroCard>
        <FootballVnextShadowPanel
          title="Team Shots v4 evidence ledger"
          model="team_shots_v4"
          rows={parseMonitorCsv(ledgerCsv)}
          candidates={parseMonitorCsv(candidatesCsv)}
          gate={gate?.team_shots_v4 ?? null}
          source={{ source: source.source, generatedAt: gate?.generated_at ?? source.hostedFileMtime ?? source.localFileMtime }}
        />
          </div>
        </details>
      </main>
    </div>
  );
}
