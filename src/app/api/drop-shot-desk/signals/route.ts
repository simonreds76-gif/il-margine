import { isAdminSession } from "@/lib/admin-auth";
import { readDay } from "@/app/drop-shot-desk/reader";
import { CIRCUITS } from "@/app/drop-shot-desk/types";
import { bigMoves } from "@/app/drop-shot-desk/signal-bell";

export const dynamic = "force-dynamic";

/** Private: big moves on today's live board for every tour, for the desk bell. */
export async function GET() {
  if (!(await isAdminSession())) return new Response(null, { status: 404 });
  const today = new Date().toISOString().slice(0, 10);
  const boards = await Promise.allSettled(CIRCUITS.map(tour => readDay(today, tour, "upcoming")));
  const signals = boards.flatMap(b => (b.status === "fulfilled" ? bigMoves(b.value.moves) : []));
  const failed = boards.some(b => b.status === "rejected");
  return Response.json({ signals, failed }, { headers: { "Cache-Control": "private, no-store" } });
}
