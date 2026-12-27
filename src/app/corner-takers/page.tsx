import SetPieceTakersPage from "@/components/SetPieceTakersPage";
import { readClubPenaltyData } from "@/lib/club-penalty-takers";
import { setPieceMetadata } from "@/lib/set-piece-pages";

export const revalidate = 43200;
export const metadata = setPieceMetadata("corners");

export default async function CornerTakersPage() {
  return <SetPieceTakersPage kind="corners" leagues={await readClubPenaltyData()} />;
}
