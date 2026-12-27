import { BASE_URL } from "@/lib/config";

export const dynamic = "force-static";

export async function GET() {
  const body = [
    "# Il Margine",
    "",
    "> Data-driven betting analysis and transparent track record.",
    "",
    "## Canonical",
    `${BASE_URL}`,
    "",
    "## Key Pages",
    `- Home: ${BASE_URL}/`,
    `- Tennis Tips: ${BASE_URL}/tennis-tips`,
    `- Player Props: ${BASE_URL}/player-props`,
    `- World Cup 2026 Picks Archive: ${BASE_URL}/world-cup-2026-free-picks`,
    `- World Cup 2026 Penalty Takers: ${BASE_URL}/penalty-takers/world-cup-2026`,
    `- Penalty Takers: ${BASE_URL}/penalty-takers`,
    `- Free-Kick Takers: ${BASE_URL}/free-kick-takers`,
    `- Corner Takers: ${BASE_URL}/corner-takers`,
    `- Goalscorer Fair Odds Lab: ${BASE_URL}/fair-odds-lab`,
    `- Track Record: ${BASE_URL}/track-record`,
    `- The Edge: ${BASE_URL}/the-edge`,
    `- FAQ: ${BASE_URL}/faq`,
    `- Resources: ${BASE_URL}/resources`,
    "",
    "## Discovery",
    `- Sitemap: ${BASE_URL}/sitemap.xml`,
    `- Robots: ${BASE_URL}/robots.txt`,
    "",
    "## Policies",
    `- Disclaimer: ${BASE_URL}/disclaimer`,
    `- Privacy Policy: ${BASE_URL}/privacy-policy`,
    `- Cookies Policy: ${BASE_URL}/cookies-policy`,
  ].join("\n");

  return new Response(body, {
    status: 200,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
