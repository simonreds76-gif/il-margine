import { redirect } from "next/navigation";

import { adminFootballIdentity } from "@/lib/admin-football-identity";
import { isAdminSession } from "@/lib/admin-auth";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import Board from "./Board";
import { readSnapshot, type Snapshot } from "./picks";

export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";
export const metadata = { title: "Player props signals", robots: { index: false, follow: false } };

async function load(): Promise<Snapshot | null> {
  try {
    const file = await getSupabaseAdmin().storage.from("statshub-daily-private")
      .download("football-evidence-v1/player-picks-v1/current.json");
    return file.error || !file.data ? null : readSnapshot(await file.data.text());
  } catch {
    return null;
  }
}

export default async function PlayerProps() {
  if (!(await isAdminSession())) redirect("/admin");
  const snapshot = await load();
  const badges: Record<string, string> = {};
  for (const m of snapshot?.matches ?? [])
    for (const club of [m.home, m.away]) badges[club] ??= adminFootballIdentity({ club }).badge;
  return (
    <main className="min-h-screen bg-[#0f1117] px-3 py-6 text-slate-100 sm:px-6 sm:py-8">
      <div className="mx-auto max-w-7xl">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs font-semibold text-emerald-300">Private, paper only</p>
            <h1 className="mt-1 text-2xl font-bold sm:text-3xl">Player props signals</h1>
          </div>
          <a href="/admin" className="inline-flex min-h-11 items-center text-sm text-emerald-200 underline underline-offset-4">Back to Admin</a>
        </header>
        {snapshot ? (
          <Board snapshot={snapshot} badges={badges} />
        ) : (
          <p role="alert" className="rounded-xl border border-amber-700 p-4 text-amber-200">
            The saved signals could not be loaded. This does not mean there are none. Refresh to try again.
          </p>
        )}
      </div>
    </main>
  );
}
