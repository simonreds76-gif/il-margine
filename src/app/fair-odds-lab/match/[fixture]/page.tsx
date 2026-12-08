import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import FixtureResearchView from "@/components/fair-odds-lab/FixtureResearchView";
import { getFixtureResearch } from "@/lib/fixture-research";
import { researchMetricCatalog } from "@/lib/football-research";
import { labBoardUrl } from "@/lib/lab-board-artifact";
import { ScorerPricingClock } from "@/components/fair-odds-lab/ScorerPricingClock";

export const metadata: Metadata = { title: "Football fixture research", robots: { index: false, follow: false } };
export const revalidate = 300;

export default async function FixtureResearchPage({params, searchParams}: {
  params: Promise<{fixture: string}>;
  searchParams: Promise<{side?: string; player?: string; competition?: string}>;
}) {
  const [{fixture}, query] = await Promise.all([params, searchParams]);
  const data = await getFixtureResearch(fixture);
  if (!data) notFound();
  return <><ScorerPricingClock kickoff={data.kickoff} changed={data.lineupChangedAt} asOf={data.assessedAt} boardAt={data.boardAt} boardUrl={labBoardUrl()}>
    <FixtureResearchView key={JSON.stringify(data.teams.map(team=>team.players.map(player=>player.name)))} data={data} catalog={researchMetricCatalog} initialSide={query.side === "1" ? 1 : 0} initialPlayer={query.player} initialCompetition={query.competition}/>
  </ScorerPricingClock><Footer/></>;
}
