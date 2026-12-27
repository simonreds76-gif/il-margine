import SetPieceTakersPage from "@/components/SetPieceTakersPage";
import { readClubPenaltyData } from "@/lib/club-penalty-takers";
import { setPieceMetadata } from "@/lib/set-piece-pages";

export const revalidate = 43200;
export const metadata = setPieceMetadata("freeKicks");

export default async function FreeKickTakersPage() {
  return <SetPieceTakersPage kind="freeKicks" leagues={await readClubPenaltyData()} />;
}
