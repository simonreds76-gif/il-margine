import Footer from "@/components/Footer";
import fs from "node:fs/promises";
import path from "node:path";
import type { Metadata } from "next";
import RelatedLinks from "@/components/RelatedLinks";
import { DailyPitchBoard } from "@/components/fair-odds-lab/DailyPitchBoard";
import { emptyBoard, isDailyBoard } from "@/components/fair-odds-lab/daily-board-data";
import { labBoardUrl, readLabArtifact } from "@/lib/lab-board-artifact";
import { buildLabBoardView } from "@/lib/lab-board-view";
import { BASE_URL } from "@/lib/config";

export const metadata: Metadata = {
  title: "Goalscorer Fair Odds Lab: Lineups & Prices",
  description: "Compare model fair odds and UK bookmaker anytime goalscorer prices across expected and confirmed starting lineups, with penalty duties and price timestamps.",
  alternates: { canonical: "/fair-odds-lab" },
  openGraph: { title: "Goalscorer Fair Odds Lab | Il Margine", url: `${BASE_URL}/fair-odds-lab`, type: "website" },
};
export const revalidate = 600;
async function readClock() { return Date.now(); }

export default async function FairOddsLabPage({ searchParams }: { searchParams?: Promise<Record<string, string | string[] | undefined>> }) {
  const params = searchParams ? await searchParams : {};
  const asOf = await readClock();
  const preview = process.env.NODE_ENV === "development" && params.preview === "1";
  const boardUrl = labBoardUrl();
  const raw = preview ? await fs.readFile(path.join(process.cwd(), "tests/fixtures/lab-daily-board.json"), "utf8").then(JSON.parse).catch(() => null) : await readLabArtifact(boardUrl);
  const board = await buildLabBoardView(isDailyBoard(raw) ? raw : emptyBoard, asOf);
  const structured = { "@context": "https://schema.org", "@type": "WebPage", name: "Goalscorer Fair Odds Lab", url: `${BASE_URL}/fair-odds-lab` };
  return <><main className="min-h-screen bg-[#0f1117] text-slate-100">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structured).replace(/</g, "\\u003c") }} />
    <DailyPitchBoard board={board} boardUrl={boardUrl} asOf={asOf} preview={preview} />
    <div className="site-container pb-10">
      <RelatedLinks title="More football research" links={[
        { href: "/penalty-takers", title: "Penalty takers", description: "First choices, deputies and the evidence for every club." },
        { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Club and manager head-to-heads for the coming fixtures." },
        { href: "/fair-odds-lab/aerial", title: "Air Control", description: "Line-up height, aerial duels and delivery." },
        { href: "/resources/fair-odds-lab-explained", title: "How fair odds work", description: "What the estimate is, and what it is not.", icon: "price" },
      ]} />
    </div>
  </main><Footer /></>;
}
