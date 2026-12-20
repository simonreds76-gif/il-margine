import { readFile } from "node:fs/promises";
import Link from "next/link";
import { redirect } from "next/navigation";
import { isAdminSession } from "@/lib/admin-auth";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import Board, { type Snapshot } from "./Board";
import s from "./desk.module.css";

export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";
export const metadata = {
  title: "Odds Drop Desk",
  robots: { index: false, follow: false, noarchive: true },
};

async function snapshot(sport: "football" | "basketball"): Promise<Snapshot | null> {
  try {
    const file = sport + ".json";
    const directory = process.env.ODDS_DROP_DIRECTORY;
    let text: string;
    if (directory) {
      const path = `${directory}/${file}`;
      text = await readFile(/* turbopackIgnore: true */ path, "utf8");
    } else {
      const storage = getSupabaseAdmin().storage;
      const bucket = "odds-drop-private";
      const info = await storage.getBucket(bucket);
      if (info.error || info.data?.public !== false) return null;
      const result = await storage.from(bucket).download(file);
      if (result.error || !result.data) return null;
      text = await result.data.text();
    }
    const data = JSON.parse(text);
    return data.sport === sport &&
      data.health &&
      Array.isArray(data.moves) &&
      data.moves.every((m: Snapshot["moves"][number]) => m.sport === sport)
      ? data
      : null;
  } catch {
    return null;
  }
}

export default async function Desk({ searchParams }: { searchParams: Promise<{ sport?: string }> }) {
  if (!(await isAdminSession())) redirect("/admin");
  const sport = (await searchParams).sport === "basketball" ? "basketball" : "football";
  const data = await snapshot(sport);
  return (
    <main className={s.desk}>
      <header className={s.header}>
        <div>
          <p className={s.kicker}>Private research · InferSports</p>
          <h1>Odds Drop Desk</h1>
        </div>
        <nav aria-label="Sport">
          {(["football", "basketball"] as const).map((option) => (
            <Link
              key={option}
              prefetch={false}
              aria-current={sport === option ? "page" : undefined}
              href={"/ops/odds-drop-desk?sport=" + option}
            >
              {option}
            </Link>
          ))}
        </nav>
      </header>
      <p className={s.note}>
        {sport === "football"
          ? "Pre-match · Full time"
          : "Pre-match · Full game · Overtime rules unverified, no UK comparison"}
        {" · UK times · Max bet: unknown"}
      </p>
      {data ? (
        <Board key={sport} data={data} />
      ) : (
        <p className={s.empty} role="status">
          No private snapshot available. Check the collector and storage.
        </p>
      )}
    </main>
  );
}
