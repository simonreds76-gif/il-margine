import { isAdminSession } from "@/lib/admin-auth";
import { oneMatch, packedList, paperRecord, sideMarkets, SPORTS } from "@/app/ops/odds-drop-desk/source";

export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";

const headers = { "Cache-Control": "private, no-store", "X-Robots-Tag": "noindex" };
const empty = (status: number) => new Response(null, { status, headers });

/**
 * Private: everything the odds drop desk loads. One route on purpose, so the
 * list and the graphs run in the same function and share one opened file.
 *   ?sport=football[&scope=all][&have=scan]  the list, 204 when `have` is the newest scan
 *   ?sport=football&fx=match[&scan=scan]     one match with its full graph, 410 when it has left the 24 hours
 *   ?side=1[&have=written]                   corners and cards, 204 when there is no newer file
 *   ?record=1                                the lab's paper record of every Bet, 204 when there is none yet
 */
export async function GET(request: Request) {
  if (!(await isAdminSession())) return empty(404);
  const query = new URL(request.url).searchParams;
  const own = query.get("record") ? "record" : query.get("side") ? "side" : null;
  if (own) {
    try {
      const side = own === "side" ? await sideMarkets() : null;
      if (side && query.get("have") === String(side.written)) return empty(204);
      const body = own === "side" ? side?.body : await paperRecord();
      if (!body) return empty(204);
      return new Response(new Blob([new Uint8Array(body)]).stream(), {
        headers: { ...headers, "Content-Type": "application/json", "Content-Encoding": "gzip" },
      });
    } catch {
      return empty(503);
    }
  }
  const sport = SPORTS.find((s) => s === query.get("sport"));
  const fx = query.get("fx");
  if (!sport || (fx != null && (!fx || fx.length > 300))) return empty(400);
  try {
    let body: Buffer;
    let timing = "";
    if (fx) {
      const match = await oneMatch(sport, fx, Number(query.get("scan")) || undefined);
      if (!match) return empty(410);
      body = match;
    } else {
      const list = await packedList(sport, query.get("scope") === "all" ? "all" : "upcoming");
      if (!list) return empty(503);
      if (query.get("have") === String(list.scan)) return empty(204);
      body = list.body;
      timing = `open;dur=${Math.round(list.took.open)}, build;dur=${Math.round(list.took.build)}`;
    }
    // Sent as a stream: a busy day's full list can pass the size limit of a single response.
    return new Response(new Blob([new Uint8Array(body)]).stream(), {
      headers: {
        ...headers,
        "Content-Type": "application/json",
        "Content-Encoding": "gzip",
        ...(timing && { "Server-Timing": timing }),
      },
    });
  } catch {
    return empty(503);
  }
}
