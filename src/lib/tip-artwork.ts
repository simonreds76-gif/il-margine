import "server-only";
import { footballArtwork } from "./football-identity-artwork";
import { tennisTeamFlag } from "./tennis-team-flags";
import { resolveTennisPortrait } from "./tennis-portrait.mjs";
import { foldNameText } from "./player-name-matching";
import { localFootballPlayer } from "./local-football-portrait";
import { resolveTeamLogoPath, resolveVerifiedTeamLogoPath } from "./team-logos";
import type { PropFixtureCrests, TipPortrait } from "./tip-artwork-types";
import { imageFor, siteIdentities } from "./identity-images";
import type { TipIdentityFields } from "./tip-identity-match";
import { tipIdentityForDisplay } from "./tip-stored-identity";

export type PickIdentity = TipIdentityFields & { id?: number; market: string; category: string; event: string; player: string | null; match_date?: string | null };
const key = (name: string) => foldNameText(name).toLowerCase().replace(/[^a-z0-9]/g, "");
// Verified editorial surname shorthand in current ATP picks. Full names still
// resolve exactly, and ambiguous names outside this context remain unresolved.
const currentAtpPortraitAliases: Record<string, string> = {
  zverev: "Alexander Zverev",
  berrettini: "Matteo Berrettini",
};

// Club-scoped editorial spellings for previously published selections.
const footballPlayers = [
  { name: "Jason Knight", alias: "Knight", club: "Bristol City" },
  { name: "David Zima", alias: "Zima", club: "Slavia Prague" },
  { name: "Ángel Recio", alias: "Recio", club: "Malaga" },
  { name: "Michael Keane", alias: "Keane", club: "Everton" },
  { name: "Tim Iroegbunam", alias: "Iroegbunam", club: "Hull" },
  { name: "Marten de Roon", alias: "De Roon", club: "Roma" },
  { name: "Mario Hermoso", alias: "Hermoso", club: "Roma" },
  { name: "Mike Maignan", alias: "Maignan", club: "Milan" },
  { name: "Jeffrey De Lange", alias: "De Lange", club: "Marseille" },
  { name: "Loris Karius", alias: "Karius", club: "Schalke 04" },
  { name: "Lukasz Skorupski", alias: "Skorupski", club: "Bologna" },
  { name: "Noel Törnqvist", alias: "Tornqvist", club: "Monza" },
];

function participants(event: string): string[] {
  const parts = event.split(/\s+(?:vs?\.?|versus)\s+|\s+[–—-]\s+/i).map((part) => part.trim());
  return parts.length === 2 && parts.every(Boolean) ? parts : [];
}

function tipClub(name:string,league:string,legacy: (name:string,league:string)=>string|null = resolveVerifiedTeamLogoPath) {
  const mapped=footballArtwork({kind:"club",name,league,size:128});
  return mapped===undefined?legacy(name,league):mapped;
}

export function tipPagePlayerName(pick: PickIdentity): string | null {
  const { player_identity_id: saved } = tipIdentityForDisplay(pick);
  if (!saved) return pick.player;
  const map = siteIdentities();
  const id = map?.lookupPublic({kind:"players",id:saved})?.id ?? saved;
  return map?.displayName("players",id) ?? pick.player;
}

export function tipFixtureClubSrc(pick: PickIdentity, side: 0 | 1, name: string,
  legacy: (name: string, league: string) => string | null): string | null {
  const stored = tipIdentityForDisplay(pick);
  const saved = side === 0 ? stored.home_club_identity_id : stored.away_club_identity_id;
  if (!saved) return legacy(name, pick.category);
  const map = siteIdentities();
  const id = map?.lookupPublic({kind:"clubs",id:saved})?.id ?? saved;
  const meta = map?.image("clubs",id) ?? null;
  const badge = imageFor({kind:"club",id,size:128},meta);
  if (meta?.blocked) return null;
  if (meta?.saved && !badge.placeholder) return badge.src;
  const canonicalName = map?.displayName("clubs", id);
  const local = resolveVerifiedTeamLogoPath(canonicalName, pick.category);
  return local ?? (badge.placeholder ? null : badge.src);
}

export function getPropFixtureCrests(pick: PickIdentity): PropFixtureCrests | undefined {
  if (pick.market !== "props") return undefined;
  const [home, away] = participants(pick.event);
  if (!home || !away) return { home: null, away: null };
  return {
    home: tipFixtureClubSrc(pick, 0, home, resolveVerifiedTeamLogoPath),
    away: tipFixtureClubSrc(pick, 1, away, resolveVerifiedTeamLogoPath),
  };
}

export function getPropFixtureBadges(pick: PickIdentity): TipPortrait[] {
  if (pick.market !== "props" || !pick.player?.trim()) return [];
  const sides = participants(pick.event);
  if (sides.length !== 2 || sides.some((club) => key(club) === key(pick.player!))) return [];
  const badges = sides.map((name, index): TipPortrait => ({
    name, src: tipFixtureClubSrc(pick, index === 0 ? 0 : 1, name, tipClub), kind: "club",
  }));
  return badges.every((badge) => badge.src) && badges[0].src !== badges[1].src ? badges : [];
}

function tennisPortrait(name: string): TipPortrait {
  const row = resolveTennisPortrait(name);
  return { name: row?.name ?? name, src: row?.src ?? null, kind: "player" };
}

export function getTipArtwork(pick: PickIdentity): TipPortrait[] {
  const sides = participants(pick.event);
  if (pick.market === "tennis") {
    if (sides.length === 2) {
      const [home, away] = sides.map(tennisTeamFlag);
      if (home && away) return [
        { name: sides[0], src: home, kind: "country" },
        { name: sides[1], src: away, kind: "country" },
      ];
    }
    // Editorial shorthand on the verified 2026 Next Gen Finals pick only.
    // Another professional player, Alessio Basile, shares the surname.
    if (pick.id === 1446 && sides.some((name) => ["sakamoto", "reisakamoto"].includes(key(name)))) {
      return sides.map((name) => tennisPortrait(key(name) === "basile" ? "Pierluigi Basile" : name));
    }
    const useCurrentAtpShorthand = pick.category === "atp" && (!pick.match_date || pick.match_date >= "2024-01-01");
    return sides.map((name) => tennisPortrait(useCurrentAtpShorthand ? currentAtpPortraitAliases[key(name)] ?? name : name));
  }
  const name = pick.player?.trim();
  const saved = tipIdentityForDisplay(pick).player_identity_id;
  if (name && saved) {
    const map = siteIdentities();
    const id = map?.lookupPublic({kind:"players",id:saved})?.id ?? saved;
    const chosen = imageFor({kind:"player",id,size:256},map?.image("players",id) ?? null);
    return [{name,src:chosen.src,kind:"player"}];
  }
  const clubPortraits = sides.map((club): TipPortrait => ({ name: club, src: tipClub(club,pick.category,resolveTeamLogoPath), kind: "club" }));
  if (!name || sides.some((club) => key(club) === key(name))) return clubPortraits;

  const mapped=footballArtwork({kind:"player",name,clubs:sides,date:pick.match_date,league:pick.category,size:256});
  if(mapped!==undefined)return [{name,src:mapped,kind:"player"}];
  const local = localFootballPlayer(name, sides);
  if (local) {
    const badge = resolveVerifiedTeamLogoPath(local.clubs[0], pick.category);
    if (local.src) return [{ name: local.name, src: local.src, kind: "player", fallbackSrc: badge }];
    return [{ name: local.clubs[0], src: badge, kind: "club" }];
  }
  const known = footballPlayers.find((row) => [row.name, row.alias].some((alias) => key(alias) === key(name))
    && sides.some((club) => key(club) === key(row.club) || (resolveTeamLogoPath(club, pick.category) != null && resolveTeamLogoPath(club, pick.category) === resolveTeamLogoPath(row.club, pick.category))));
  if (known) return [{ name: known.club, src: resolveVerifiedTeamLogoPath(known.club, pick.category), kind: "club" }];
  return clubPortraits;
}
