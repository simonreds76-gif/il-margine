import type { MetadataRoute } from "next";
import { BASE_URL } from "@/lib/config";
import { readWtaArchive, readWtaRelease } from "@/lib/wta-archive.mjs";
import { playerDirectory } from "@/lib/atlas-player-pages.mjs";

// Kept apart from the main sitemap, which is rebuilt every hour and must not load the archive.
export const dynamic = "force-static";
export const revalidate = false;

export default function sitemap(): MetadataRoute.Sitemap {
  const checked = new Date(`${readWtaRelease().checkedAt}T12:00:00Z`), base = `${BASE_URL}/return-atlas/wta`;
  return [
    { url: base, lastModified: checked, changeFrequency: "weekly", priority: 0.8 },
    ...["players", "tournaments", "odds"].map(page => ({ url: `${base}/${page}`, lastModified: checked, changeFrequency: "weekly" as const, priority: 0.7 })),
    ...playerDirectory(readWtaArchive()).map(player => ({ url: `${base}/players/${player.slug}`, lastModified: checked, changeFrequency: "weekly" as const, priority: 0.6 })),
  ];
}
