import { readCoverage } from "@/app/drop-shot-desk/coverage-reader";

export const dynamic = "force-dynamic";
export async function GET(request: Request) {
  const tour = new URL(request.url).searchParams.get("tour");
  if (tour !== "ATP" && tour !== "WTA") return new Response(null, {status: 400});
  const report = await readCoverage(tour);
  return Response.json(report, {status: report ? 200 : 503, headers: {
    "Cache-Control": report ? "public, max-age=0, s-maxage=30" : "no-store",
  }});
}
