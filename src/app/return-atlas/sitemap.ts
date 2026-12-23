import type { MetadataRoute } from "next";
import { BASE_URL } from "@/lib/config";
import { readAtlasArchive } from "@/lib/atlas-player-archive.mjs";
import { playerDirectory } from "@/lib/atlas-player-pages.mjs";

// Kept apart from the main sitemap, which is rebuilt every hour and must not load the archive.
export const dynamic = "force-static";
export const revalidate = false;

const PAGES_PUBLISHED = "2026-12-23";
const changed = (day: string) => new Date(`${day > PAGES_PUBLISHED ? day : PAGES_PUBLISHED}T12:00:00Z`);

export default function sitemap(): MetadataRoute.Sitemap {
  const players = playerDirectory(readAtlasArchive());
  const newest = players.reduce((day, player) => player.last > day ? player.last : day, "");
  return [
    { url: `${BASE_URL}/return-atlas/players`, lastModified: changed(newest), changeFrequency: "weekly", priority: 0.7 },
    ...players.map(player => ({ url: `${BASE_URL}/return-atlas/players/${player.slug}`, lastModified: changed(player.last), changeFrequency: "weekly" as const, priority: 0.6 })),
  ];
}
