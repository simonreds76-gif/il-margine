import Footer from "@/components/Footer";
import fs from "node:fs/promises";
import path from "node:path";
import type { Metadata } from "next";
import RelatedLinks from "@/components/RelatedLinks";
import { DailyPitchBoard } from "@/components/fair-odds-lab/DailyPitchBoard";
import { emptyBoard, isDailyBoard } from "@/components/fair-odds-lab/daily-board-data";
import { LabHitsSection } from "@/components/fair-odds-lab/LabHitsSection";
import { labArtifactUrl, labBoardUrl, readLabArtifact } from "@/lib/lab-board-artifact";
import { BASE_URL } from "@/lib/config";
import { anytimeMarket, anytimePrices } from "@/lib/football-uk-prices";
import { fixtureScorerPrices } from "@/lib/fixture-scorer-prices";
import { publishedClub } from "@/lib/published-football-research";
import { savedFootballPhoto } from "@/components/fair-odds-lab/board-portraits";
import { localFootballPortrait } from "@/lib/local-football-portrait";
import { latestPlayedLeagueDate, researchPlayer } from "@/lib/football-research";
import { researchClubSlug } from "@/lib/football-research-links";

export const metadata: Metadata = {
  title: "Goalscorer Fair Odds Lab: Lineups & Prices",
  description: "Compare model fair odds and UK bookmaker anytime goalscorer prices across expected and confirmed starting lineups, with penalty duties and price timestamps.",
  alternates: { canonical: "/fair-odds-lab" },
  openGraph: { title: "Goalscorer Fair Odds Lab | Il Margine", url: `${BASE_URL}/fair-odds-lab`, type: "website" },
};
export const revalidate = 300;
type Highlight = { id: string; player: string; player_photo_url?: string; match: string; date: string; best_odds: number; fair_odds: number;
  league?: string; competition?: string; team?: string; best_bookmaker?: string; goals_scored: number; super_sub_win?: boolean; super_sub_replacement?: string; super_sub_replacement_goals?: number };

async function readClock() { return Date.now(); }

function highlightPortrait(h: Highlight) {
  const saved = localFootballPortrait(h.player, h.team ? [h.team] : h.match.split(/\s+v(?:s)?\.?\s+/i));
  return saved?.src ?? (savedFootballPhoto(h.player_photo_url) ? h.player_photo_url : undefined);
}

export default async function FairOddsLabPage({ searchParams }: { searchParams?: Promise<Record<string, string | string[] | undefined>> }) {
  const params = searchParams ? await searchParams : {};
  const asOf = await readClock();
  const preview = process.env.NODE_ENV === "development" && params.preview === "1";
  const boardUrl = labBoardUrl();
  const [raw, highlightsRaw] = await Promise.all([
    preview ? fs.readFile(path.join(process.cwd(), "tests/fixtures/lab-daily-board.json"), "utf8").then(JSON.parse).catch(() => null) : readLabArtifact(boardUrl),
    readLabArtifact(process.env.FAIR_ODDS_LAB_HIGHLIGHTS_URL?.trim() || labArtifactUrl("highlights.json")),
  ]);
  const source = isDailyBoard(raw) ? raw : emptyBoard;
  const roster = new Set(source.fixtures.flatMap(f => f.teams.map(team => researchClubSlug(f.league,team.name))).filter((s):s is string => !!s));
  const clubs = new Map(await Promise.all([...roster].map(async slug => [slug,await publishedClub(slug)] as const)));
  const board = { ...source, fixtures: await Promise.all(source.fixtures.map(async f => {
    const readOdds = await fixtureScorerPrices(f);
    return { ...f, teams: f.teams.map((team,side) => {
    const slug = researchClubSlug(f.league,team.name);
    const record = slug ? clubs.get(slug) : null;
    const club = record?.club;
    return {...team,players:team.players.map(p => {
      const profile = club ? researchPlayer(club,p.name) : null;
      const offers = readOdds(side,profile?.slug);
      if (p.bookmakerOdds && p.priceCapturedAt) offers.push({
        market:anytimeMarket, side:"To score", line:null, bookmaker:"Bet365", decimal:p.bookmakerOdds,
        capturedAt:p.priceCapturedAt,kickoff:f.kickoffUtc,fixture:f.teams.map(t=>t.name).join(" v "),
      });
      const date = latestPlayedLeagueDate(profile?.matches ?? [],Math.min(asOf,Date.parse(f.kickoffUtc)));
      const savedPhoto = localFootballPortrait(p.name,[team.name])?.src;
      return {...p,atgPrices:anytimePrices(offers),latestLeagueAppearance:date ?? p.latestLeagueAppearance,historyVerifiedAt:record?.verifiedThrough ?? null,
        photoUrl:savedPhoto ?? (savedFootballPhoto(p.photoUrl) ? p.photoUrl : null)};
    })};
    })};
  })) };
  const highlights: Highlight[] = highlightsRaw && typeof highlightsRaw === "object" && "highlights" in highlightsRaw && Array.isArray(highlightsRaw.highlights) ? highlightsRaw.highlights.filter((h: Highlight) =>
    h && typeof h.player === "string" && typeof h.match === "string" && Number.isFinite(h.best_odds) && h.best_odds > 1 &&
    Number.isFinite(h.fair_odds) && h.fair_odds > 1 && h.best_odds > h.fair_odds &&
    (h.super_sub_win ? h.best_bookmaker?.toLowerCase().replace(/[^a-z0-9]/g, "") === "bet365" && !!h.super_sub_replacement?.trim() && (h.super_sub_replacement_goals ?? 0) > 0 : h.goals_scored > 0)).slice(0, 6) : [];
  const structured = { "@context": "https://schema.org", "@type": "WebPage", name: "Goalscorer Fair Odds Lab", url: `${BASE_URL}/fair-odds-lab` };
  return <><main className="min-h-screen bg-[#0f1117] text-slate-100">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structured).replace(/</g, "\\u003c") }} />
    <DailyPitchBoard initial={board} boardUrl={boardUrl} asOf={asOf} preview={preview} highlights={
      <LabHitsSection highlights={highlights.map(h => ({
        id: h.id, player: h.player, playerPhotoUrl: highlightPortrait(h), match: h.match, date: h.date, team: h.team, league: h.league,
        competition: h.competition || "Goalscorer", bestBookmaker: h.best_bookmaker || "Bet365",
        bestOdds: h.best_odds, fairOdds: h.fair_odds, goalsScored: h.goals_scored,
        superSubWin: h.super_sub_win, superSubReplacement: h.super_sub_replacement, superSubReplacementGoals: h.super_sub_replacement_goals,
        modelChancePct: 100 / h.fair_odds, marketChancePct: 100 / h.best_odds,
        priceGapPp: 100 / h.fair_odds - 100 / h.best_odds,
      }))} />
    } />
    <div className="site-container pb-10">
      <RelatedLinks title="Put the price in context." links={[
        { href: "/resources/fair-odds-lab-explained", title: "How fair odds work", description: "Understand the estimate and compare the same market.", icon: "price" },
        { href: "/fair-odds-lab/aerial", title: "Air Control", description: "Explore height, aerial profiles and delivery." },
        { href: "/penalty-takers", title: "Penalty taker intelligence", description: "Check first choices, deputies and the evidence." },
        { href: "/tools", title: "All betting tools", description: "Explore research, pricing and staking tools." },
      ]} />
    </div>
  </main><Footer /></>;
}
