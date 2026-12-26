import "server-only";
import { cache } from "react";
import { labArtifactUrl, readLabArtifact } from "./lab-board-artifact";
import { researchClub, researchSnapshot, type ResearchClub } from "./football-research";

type ClubEntry = {path:string; asOf:string; verifiedThrough:string|null; complete:boolean};
type Manifest = {
  schema:1; season:string; asOf:string; clubs:Record<string,ClubEntry>;
  scorerPrices?:{path:string;asOf:string}|null;
};

const object = (value:unknown): value is Record<string,unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const stamp = (value: unknown) => typeof value === "string" ? Date.parse(value) : NaN;

export const publishedResearch = cache(async (): Promise<Manifest|null> => {
  const data = await readLabArtifact(labArtifactUrl("research/manifest.json"));
  if (!object(data) || data.schema !== 1 || !object(data.clubs) || typeof data.season !== "string" ||
      !Number.isFinite(stamp(data.asOf)) || stamp(data.asOf) > Date.now()+60_000) return null;
  return data as unknown as Manifest;
});

export async function readPublishedResearchFile(path:string) {
  try {
    const response = await fetch(labArtifactUrl(path), {cache:"force-cache",signal:AbortSignal.timeout(5000)});
    return response.ok ? await response.json() as unknown : null;
  } catch { return null; }
}

function compatibleSeason(season:string) {
  const short = (s:string) => s.replace(/\/(\d{2})(\d{2})$/, "/$2");
  return short(season) === short(researchSnapshot.season);
}

export const publishedClub = cache(async (slug:string) => {
  const bundled=researchClub(slug);
  const fallback={club:bundled,asOf:researchSnapshot.asOf,verifiedThrough:null as string|null};
  if (!bundled || !/^[a-z0-9-]+$/.test(slug)) return fallback;
  const manifest=await publishedResearch();
  const entry=manifest?.clubs[slug];
  if (!manifest || !compatibleSeason(manifest.season) || !entry || typeof entry.path !== "string" ||
      !new RegExp("^research/clubs/"+slug+"-[a-f0-9]{12,64}\\.json$").test(entry.path)) return fallback;
  const asOf=entry.asOf || manifest.asOf;
  if (!(stamp(asOf)>=stamp(fallback.asOf) && stamp(asOf)<=stamp(manifest.asOf))) return fallback;
  const club=await readPublishedResearchFile(entry.path);
  if (!object(club) || club.slug!==slug || club.league!==bundled.league || club.name!==bundled.name ||
      !Array.isArray(club.matches) || !Array.isArray(club.players) || !Array.isArray(club.quotes) ||
      !club.players.every(p => object(p) && typeof p.slug==="string" && typeof p.name==="string" &&
        Array.isArray(p.aliases) && Array.isArray(p.matches) && Array.isArray(p.quotes))) return fallback;
  return {club:club as unknown as ResearchClub,asOf,verifiedThrough:entry.complete===true &&
    stamp(entry.verifiedThrough)<=stamp(manifest.asOf) ? entry.verifiedThrough:null};
});
