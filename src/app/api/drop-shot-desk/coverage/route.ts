import { readCoverage } from "@/app/drop-shot-desk/coverage-reader";
import { latestScanTime } from "@/app/drop-shot-desk/reader";

export const dynamic = "force-dynamic";
export async function GET(request: Request) {
  const tour = new URL(request.url).searchParams.get("tour");
  if (tour === "ITF") {
    // No official calendar for ITF; the open page still asks when the newest scan was saved.
    const scan = await latestScanTime().catch(() => null);
    return Response.json(null, {status: scan ? 200 : 503, headers: scan
      ? { "Cache-Control": "public, max-age=0, s-maxage=60", "X-Desk-Odds-Scan": scan } : { "Cache-Control": "no-store" }});
  }
  if (tour !== "ATP" && tour !== "WTA") return new Response(null, {status: 400});
  const [report, scan] = await Promise.all([readCoverage(tour), latestScanTime().catch(() => null)]);
  return Response.json(report, {status: report ? 200 : 503, headers: {
    "Cache-Control": report ? "public, max-age=0, s-maxage=60" : "no-store",
    ...(scan ? { "X-Desk-Odds-Scan": scan } : {}),
  }});
}
