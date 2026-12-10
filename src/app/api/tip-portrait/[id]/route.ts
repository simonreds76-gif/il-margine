import { isIdentityImage } from "@/lib/identity-image-params";
import { unstable_cache } from "next/cache";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { getTipArtwork } from "@/lib/tip-artwork";

export const runtime = "nodejs";
export const maxDuration = 15;

const readPick = (id: number) => unstable_cache(async () => {
  const { data, error } = await getSupabaseAdmin().from("bets")
    .select("market, category, event, player, match_date").eq("id", id).maybeSingle();
  if (error) throw new Error("Pick lookup unavailable");
  return data;
}, ["tip-portrait-pick-v3", String(id)], { revalidate: 60, tags: [`tip-portrait:${id}`] })();

function portraitRedirect(source: string, request: Request) {
  const width = new URL(request.url).searchParams.get("thumb");
  const location = ["64", "96", "256"].includes(width ?? "")
    ? `/_next/image?url=${encodeURIComponent(source)}&w=${width}&q=75`
    : source;
  return new Response(null, { status: 307, headers: {
    Location: location,
    "Cache-Control": "public, max-age=300, s-maxage=21600",
    "X-Content-Type-Options": "nosniff",
  } });
}

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[1-9]\d{0,9}$/.test(id)) return new Response(null, { status: 400 });
  try {
    const pick = await readPick(Number(id));
    const artwork = pick?.market !== "tennis" && pick?.player ? getTipArtwork(pick) : [];
    const source = artwork.length === 1 ? artwork[0].src : null;
    if(source && (isIdentityImage(source,"player") || isIdentityImage(source,"club") || source==="/images/placeholder-player.svg"))return new Response(null,{status:307,headers:{Location:source,"Cache-Control":"no-store"}});
    if (source?.startsWith("/players/football/") || source?.startsWith("/team-logos/")) {
      return portraitRedirect(source, request);
    }
    return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
  } catch {
    // A source outage must not prevent publishing a tip or break the page.
    // A later image request retries; do not permanently save an empty portrait.
    return new Response(null, { status: 503, headers: { "Cache-Control": "no-store", "Retry-After": "60" } });
  }
}
