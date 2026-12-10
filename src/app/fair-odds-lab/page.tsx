import Footer from "@/components/Footer";
import fs from "node:fs/promises";
import path from "node:path";
import type { Metadata } from "next";
import RelatedLinks from "@/components/RelatedLinks";
import { DailyPitchBoard } from "@/components/fair-odds-lab/DailyPitchBoard";
import { emptyBoard, isDailyBoard } from "@/components/fair-odds-lab/daily-board-data";
import { LabHitsSection, type HitsRecord } from "@/components/fair-odds-lab/LabHitsSection";
import { researchPlayer } from "@/lib/football-research";
import { researchClubSlug } from "@/lib/football-research-links";
import { publishedClub } from "@/lib/published-football-research";
import { labArtifactUrl, labBoardUrl, readLabArtifact } from "@/lib/lab-board-artifact";
import { buildLabBoardView } from "@/lib/lab-board-view";
import { BASE_URL } from "@/lib/config";
import previewHighlights from "../../../public/fair-odds-lab/highlights.json";
import { savedFootballPhoto } from "@/components/fair-odds-lab/board-portraits";
import { footballArtwork } from "@/lib/football-identity-artwork";
import { localFootballPortrait } from "@/lib/local-football-portrait";

export const metadata: Metadata = {
  title: "Goalscorer Fair Odds Lab: Lineups & Prices",
  description: "Compare model fair odds and UK bookmaker anytime goalscorer prices across expected and confirmed starting lineups, with penalty duties and price timestamps.",
  alternates: { canonical: "/fair-odds-lab" },
  openGraph: { title: "Goalscorer Fair Odds Lab | Il Margine", url: `${BASE_URL}/fair-odds-lab`, type: "website" },
};
export const revalidate = 300;
type Highlight = { id: string; player: string; player_photo_url?: string; match: string; date: string; kickoff?: string; settled_at?: string; call_type?: string; best_odds: number; fair_odds: number;
  league?: string; competition?: string; team?: string; best_bookmaker?: string; goals_scored: number; super_sub_win?: boolean; super_sub_replacement?: string; super_sub_replacement_goals?: number };

async function readClock() { return Date.now(); }

function highlightPortrait(h: Highlight) {
  const image=footballArtwork({kind:"player",name:h.player,clubs:h.team?[h.team]:h.match.split(/\s+v(?:s)?\.?\s+/i),date:h.kickoff??h.date,league:h.league,size:96});
  if(image!==undefined)return image??undefined;
  const saved = localFootballPortrait(h.player, h.team ? [h.team] : h.match.split(/\s+v(?:s)?\.?\s+/i));
  return saved?.src ?? (savedFootballPhoto(h.player_photo_url) ? h.player_photo_url : undefined);
}

const count = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value >= 0;
const text = (value: unknown) => typeof value === "string" && value ? value : null;

/** Reconciliation counts are shown only when the publisher supplied a complete, self-consistent set. */
function hitsRecord(raw: unknown): HitsRecord | null {
  const r = raw && typeof raw === "object" ? raw as Record<string, unknown> : null;
  if (!r || !count(r.settled) || !count(r.positive_ev_settled) || !count(r.positive_ev_won) || !count(r.super_sub_wins) ||
      r.positive_ev_won > r.positive_ev_settled || r.positive_ev_settled > r.settled || r.super_sub_wins > r.positive_ev_won) return null;
  return { settled: r.settled, positiveEvSettled: r.positive_ev_settled, positiveEvWon: r.positive_ev_won, superSubWins: r.super_sub_wins,
    firstDate: text(r.first_settled_date), lastDate: text(r.last_settled_date), lastSettledAt: text(r.last_settled_at) };
}

export default async function FairOddsLabPage({ searchParams }: { searchParams?: Promise<Record<string, string | string[] | undefined>> }) {
  const params = searchParams ? await searchParams : {};
  const asOf = await readClock();
  const preview = process.env.NODE_ENV === "development" && params.preview === "1";
  const boardUrl = labBoardUrl();
  const [raw, highlightsRaw] = await Promise.all([
    preview ? fs.readFile(path.join(process.cwd(), "tests/fixtures/lab-daily-board.json"), "utf8").then(JSON.parse).catch(() => null) : readLabArtifact(boardUrl),
    process.env.VERCEL_ENV === "preview" && process.env.FAIR_ODDS_LAB_REVIEW_DATA === "1"
      ? previewHighlights : readLabArtifact(process.env.FAIR_ODDS_LAB_HIGHLIGHTS_URL?.trim() || labArtifactUrl("highlights.json")),
  ]);
  const board = await buildLabBoardView(isDailyBoard(raw) ? raw : emptyBoard, asOf);
  const payload = highlightsRaw && typeof highlightsRaw === "object" ? highlightsRaw as Record<string, unknown> : {};
  // A winner is a settled call whose recorded price was above our fair at the time. Super Sub wins need the
  // Bet365 price and a named replacement who scored; the original player is still the call.
  const order = (h: Highlight) => `${h.kickoff || h.date}|${h.settled_at ?? ""}`;
  const highlights: Highlight[] = Array.isArray(payload.highlights) ? payload.highlights.filter((h: Highlight) =>
    h && typeof h.id === "string" && typeof h.player === "string" && typeof h.match === "string" && typeof h.date === "string" &&
    Number.isFinite(h.best_odds) && h.best_odds > 1 && Number.isFinite(h.fair_odds) && h.fair_odds > 1 && h.best_odds > h.fair_odds &&
    (h.super_sub_win ? h.best_bookmaker?.toLowerCase().replace(/[^a-z0-9]/g, "") === "bet365" && !!h.super_sub_replacement?.trim() && (h.super_sub_replacement_goals ?? 0) > 0 : h.goals_scored > 0))
    .sort((a: Highlight, b: Highlight) => order(b).localeCompare(order(a))).slice(0, 6) : [];
  // A winner opens that player's own record (shots, goals and match log in the club squad). The link is
  // offered only when the club and the player each resolve to exactly one published profile.
  const playerPages = await Promise.all(highlights.map(async h => {
    const slug = h.league && h.team ? researchClubSlug(h.league, h.team) : null;
    const club = slug ? (await publishedClub(slug).catch(() => null))?.club : null;
    const profile = club ? researchPlayer(club, h.player) : null;
    return profile ? `/football-atlas/clubs/${slug}?player=${encodeURIComponent(profile.slug)}#players` : undefined;
  }));
  const structured = { "@context": "https://schema.org", "@type": "WebPage", name: "Goalscorer Fair Odds Lab", url: `${BASE_URL}/fair-odds-lab` };
  return <><main className="min-h-screen bg-[#0f1117] text-slate-100">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structured).replace(/</g, "\\u003c") }} />
    <DailyPitchBoard board={board} boardUrl={boardUrl} asOf={asOf} preview={preview} hits={
      <LabHitsSection record={hitsRecord(payload.reconciliation)} publishedAt={text(payload.generated_at)} highlights={highlights.map((h, i) => ({
        id: h.id, player: h.player, playerPhotoUrl: highlightPortrait(h), match: h.match, date: h.date, kickoff: h.kickoff, team: h.team, league: h.league,
        href: playerPages[i],
        kind: h.call_type === "issued_call" || h.call_type === "price_comparison" ? h.call_type : undefined,
        competition: h.competition || "Goalscorer", bestBookmaker: h.best_bookmaker || "Bet365",
        bestOdds: h.best_odds, fairOdds: h.fair_odds, goalsScored: h.goals_scored,
        superSubWin: h.super_sub_win, superSubReplacement: h.super_sub_replacement, superSubReplacementGoals: h.super_sub_replacement_goals,
        modelChancePct: 100 / h.fair_odds, marketChancePct: 100 / h.best_odds,
        priceGapPp: 100 / h.fair_odds - 100 / h.best_odds,
      }))} />
    } />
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
