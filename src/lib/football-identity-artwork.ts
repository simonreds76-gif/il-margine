import "server-only";
import {
  plural,
  siteIdentities,
  imageFor,
  type ImageQuery,
  type ImageKind,
} from "./identity-images";
const leagues: Record<string, [string, string]> = {
  epl: ["Premier League", "England"],
  pl: ["Premier League", "England"],
  premierleague: ["Premier League", "England"],
  seriea: ["Serie A", "Italy"],
  laliga: ["La Liga", "Spain"],
  bundesliga: ["Bundesliga", "Germany"],
  ligue1: ["Ligue 1", "France"],
};
export function publicImageMeta(q: ImageQuery) {
  // Undefined means no pack has been published. Null means an unknown ID in a published pack.
  return siteIdentities()?.image(plural[q.kind], q.id);
}
type Artwork = {
  kind: ImageKind;
  name: string;
  size: number;
  league?: string | null;
  clubs?: string[];
  date?: string | null;
};
// Undefined permits the ordinary matcher. A hold or blocked image is terminal.
export function atlasPortrait(season: string, club: string, player: string, map = siteIdentities()) {
  const key = ["atlas-portrait", season.replace("/", "-"), club, player].join("/");
  const id = map?.atlasChoice(key);
  if (id === undefined) return undefined;
  return imageFor({kind:"player", id:id ?? "", size:96}, id ? map?.image("players",id) : null).src;
}

export function footballArtwork(
  input: Artwork,
  map = siteIdentities(),
): string | null | undefined {
  if (!map) return imageFor({kind:input.kind, id:"", size:input.size}, null).src;
  const { name, kind, size } = input;
  const scope =
    leagues[(input.league ?? "").toLowerCase().replace(/[^a-z0-9]/g, "")];
  const league = scope
    ? map.lookupPublic({ kind: "leagues", name: scope[0], country: scope[1] })
        ?.id
    : undefined;
  const club = (text: string) =>
    map.lookupPublic({ kind: "clubs", name: text, league, country: scope?.[1] })
      ?.id;
  let id: string | undefined;
  if (kind === "player" && input.date) {
    const clubs = (input.clubs ?? []).map(club);
    if (clubs.length && clubs.every((id) => id !== undefined)) {
      const date = input.date.slice(0, 10);
      id = (clubs.length === 2
        ? map.lookupFixturePlayerArtwork(name, date, clubs)
        : map.lookupFixturePlayer(name, date, clubs)?.id) ?? undefined;
    }
  } else if (kind === "club") {
    id = club(name);
  } else if (kind === "league") {
    id = league ?? map.lookupPublic({ kind: "leagues", name })?.id;
  }
  if (!id) return undefined;
  const meta = map.image(plural[kind], id);
  const chosen = imageFor({ id, kind, size }, meta);
  if (chosen.placeholder && !meta?.blocked) return undefined;
  return chosen.placeholder && kind === "club" ? null : chosen.src;
}
