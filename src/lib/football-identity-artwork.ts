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
  "premier-league": ["Premier League", "England"],
  "serie-a": ["Serie A", "Italy"],
  "la-liga": ["La Liga", "Spain"],
  bundesliga: ["Bundesliga", "Germany"],
  "ligue-1": ["Ligue 1", "France"],
};
export function publicImageMeta(q: ImageQuery) {
  return siteIdentities()?.image(plural[q.kind], q.id) ?? null;
}
type Artwork = {
  kind: ImageKind;
  name: string;
  size: number;
  league?: string | null;
  clubs?: string[];
  date?: string | null;
};
// Undefined allows callers to keep the existing site artwork until the approved public pack arrives.
export function footballArtwork(
  input: Artwork,
  map = siteIdentities(),
): string | null | undefined {
  if (!map) return undefined;
  const { name, kind, size } = input;
  const scope =
    leagues[(input.league ?? "").trim().toLowerCase().replace(/\s+/g, "-")];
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
      const hit = map.lookupFixturePlayer(name, input.date.slice(0, 10), clubs);
      id = hit?.id;
    }
  } else if (kind === "club") {
    id = club(name);
  } else if (kind === "league") {
    id = league ?? map.lookupPublic({ kind: "leagues", name })?.id;
  }
  id ??= "";
  const chosen = imageFor({ id, kind, size }, map.image(plural[kind], id));
  return chosen.placeholder && kind === "club" ? null : chosen.src;
}
