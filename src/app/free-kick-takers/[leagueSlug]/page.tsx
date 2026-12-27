import type { Metadata } from "next";
import { notFound } from "next/navigation";
import SetPieceTakersPage from "@/components/SetPieceTakersPage";
import { CLUB_LEAGUES, readClubPenaltyData } from "@/lib/club-penalty-takers";
import { setPieceMetadata } from "@/lib/set-piece-pages";

export const revalidate = 43200;
export const dynamicParams = false;
type PageProps = { params: Promise<{ leagueSlug: string }> };

export function generateStaticParams() {
  return CLUB_LEAGUES.map(league => ({ leagueSlug: league.key }));
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { leagueSlug } = await params, league = CLUB_LEAGUES.find(item => item.key === leagueSlug);
  return league ? setPieceMetadata("freeKicks", league) : {};
}

export default async function LeagueFreeKickTakersPage({ params }: PageProps) {
  const { leagueSlug } = await params, leagues = await readClubPenaltyData(), league = leagues.find(item => item.key === leagueSlug);
  if (!league) notFound();
  return <SetPieceTakersPage kind="freeKicks" leagues={leagues} league={league} />;
}
