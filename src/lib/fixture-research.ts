import "server-only";
import { publishedClub } from "./published-football-research";
import { readLabBoard } from "./lab-board-artifact";
import { labFixtureSlug, labFixtureHref } from "./lab-fixture-route";
import { labCrest } from "./lab-crest";
import type { FixtureCard } from "@/components/football-atlas/fixtures/types";
import type { MatchdayExtras } from "@/components/football-atlas/fixtures/extras";
import { researchClubSlug, researchNameKey } from "./football-research-links";
import { latestPlayedLeagueDate, researchClub, researchPlayer, researchSnapshot } from "./football-research";
import type { ResearchClub, ResearchQuote } from "./football-research";
import { isDailyBoard, type BoardFixture, type DailyBoard } from "@/components/fair-odds-lab/daily-board-data";
import { footballArtwork } from "./football-identity-artwork";
import { localFootballPortrait } from "./local-football-portrait";
import archive from "@/data/football-lab-replay.json";
import { tacticalChangeTime, tacticalLineups } from "./football-tactical-lineups";
import { researchCupClub } from "./football-research-cups";
import confirmedLeagueXIs from "@/data/football-confirmed-league-lineups.json";
import { anytimePrices, ukFootballBookLogo } from "./football-uk-prices";
import { boardOffers } from "./board-prices";
import { fixtureScorerPrices } from "./fixture-scorer-prices";
import { exactScorerForecast, liveScorerForecast, newestScorerForecast } from "./fixture-scorer-model";
import { lineupPenalty, penaltyContext, readPenaltyDirectory, readPitchPenaltyGuides } from "@/components/fair-odds-lab/lineup-penalty";
import { publishedSignals, signalFor } from "./lab-published-signals";
import { unsupportedPenalty } from "@/components/fair-odds-lab/scorer-comparison";

const savedBoard: DailyBoard | null = isDailyBoard(archive) ? archive : null;

function clubKey(league: string, name: string) {
  return researchClubSlug(league, name) ?? researchNameKey(name);
}

/** A player's saved photo, or null: a missing face is a silhouette, never another player. */
export function playerFace(name: string, club: string, league: string) {
  return footballArtwork({ kind: "player", name, clubs: [club], league, size: 96 }) ?? localFootballPortrait(name, [club])?.src ?? null;
}

/** The Lab page for each fixture it covers, with the three likeliest scorers a side once an eleven is known. */
export async function matchdayLab(fixtures: FixtureCard[]): Promise<MatchdayExtras["lab"]> {
  const live = await readLabBoard();
  const records = new Map([...(savedBoard?.fixtures ?? []), ...live.fixtures].map(f => [labFixtureSlug(f),f]));
  const result: MatchdayExtras["lab"] = {};
  for (const f of fixtures) {
    const lookup = [f.home, f.away].map(c => researchClubSlug(f.league,c.name));
    if (lookup.some(slug => !slug)) continue;
    const matches = [...records.values()].filter(b => Date.parse(b.kickoffUtc) === Date.parse(f.kickoff) &&
      b.teams.every((t,i) => researchClubSlug(b.league,t.name) === lookup[i]));
    if (matches.length !== 1) continue;
    result[f.id] = { href: labFixtureHref(matches[0]), scorers: matches[0].teams.map(team => team.players
      .filter(p => p.pricingStatus === "available" && p.fairOdds && p.modelProbability)
      .sort((a, b) => b.modelProbability! - a.modelProbability!).slice(0, 3).map(p => ({ name: p.name, image: playerFace(p.name, team.name, f.league), fair: p.fairOdds! }))) };
  }
  return result;
}

function exactFixture(q: ResearchQuote, fixture: BoardFixture) {
  const clubs = q.fixture.split(/\s+v(?:s)?\.?\s+/i);
  return clubs.length === 2 && Number.isFinite(q.decimal) && q.decimal > 1 &&
    Date.parse(q.kickoff) === Date.parse(fixture.kickoffUtc) &&
    Date.parse(q.capturedAt) < Date.parse(fixture.kickoffUtc) &&
    clubs.every((name, i) => clubKey(fixture.league, name) === clubKey(fixture.league, fixture.teams[i].name));
}

export async function getFixtureResearch(slug: string) {
  const live = await readLabBoard();
  const liveFixture = live.fixtures.find(f => labFixtureSlug(f) === slug);
  const snapshot = liveFixture ? live : savedBoard;
  const fixture = liveFixture ?? snapshot?.fixtures.find(f => labFixtureSlug(f) === slug);
  return fixture && snapshot ? buildFixtureResearch(fixture, snapshot, !liveFixture) : null;
}

function identity(club: ResearchClub | null, name: string) {
  return (club && researchPlayer(club, name)?.slug) || researchNameKey(name);
}

async function buildFixtureResearch(fixture: BoardFixture, snapshot: DailyBoard, archived: boolean) {
  const kickoff = Date.parse(fixture.kickoffUtc);
  const tactics = tacticalLineups(fixture);
  const lineupChangedAt = tacticalChangeTime(fixture,tactics);
  const [scorerPrices,guides,records,directory,signals] = await Promise.all([
    // An unreadable guide yields no taker: the model's own taker is then not compared, and the page still loads.
    fixtureScorerPrices(fixture), readPitchPenaltyGuides().catch(() => []), Promise.all(fixture.teams.map(team => {
      const slug = researchClubSlug(fixture.league,team.name);
      return slug ? publishedClub(slug) : null;
    })), readPenaltyDirectory(), publishedSignals(),
  ]);
  const nameKeys = fixture.teams.flatMap(t => t.players.map(p => researchNameKey(p.name)));
  // Statistics open on the competition being played. A cup tie is never answered with league data.
  const domestic = records.map(r => r?.club?.league).find(Boolean) ?? null;
  const scope = !domestic || researchNameKey(domestic) === researchNameKey(fixture.competition) ||
    researchClubSlug(fixture.competition, fixture.teams[0].name) ? "league" : fixture.competition;
  const squads = fixture.teams.map((team, side) => {
      const club = records[side]?.club ?? null;
      const clubSlug = club?.slug;
      const sheet = tactics[side];
      const status = sheet?.status ?? (team.players.length ? fixture.lineupStatus : "pending");
      const players = sheet?.players ?? team.players.map(p => ({
        name:p.name, profileName:undefined, role:p.role, number:p.number, row:null, slot:null,
      }));
      const guide = lineupPenalty(guides,club,players,kickoff);
      const published = guides.filter(g => g.clubSlug === clubSlug && Date.parse(g.lastUpdated) <= kickoff);
      const hierarchy = published.length === 1 ? published[0].ordered.slice(0,3) : [];
      const formation = sheet?.formation || team.formation || null;
      return {team,club,sheet,players,guide,status,formation,hierarchy};
  });
  const selection = squads.map(s => ({
    club:s.club?.slug ?? null, status:s.status, formation:s.formation, players:s.players,
    taker:s.guide?.name ?? null, rank:s.guide?.rank ?? null, hierarchy:s.hierarchy,
    playerNames:s.players.map(p=>p.profileName ?? p.name),
    identity:(name:string)=>s.club ? researchPlayer(s.club,name)?.slug ?? null : null,
  }));
  const now=Date.now();
  const replay=exactScorerForecast(fixture.league,fixture.kickoffUtc,selection,lineupChangedAt,now);
  const live=liveScorerForecast(fixture,snapshot.generatedAt,selection,lineupChangedAt,now);
  const forecast=newestScorerForecast(replay,live);
  const teams = squads.map(({team,club,sheet,players,guide,status,formation},side) => {
      const cups = club ? researchCupClub(club.slug) : null;
      const forecastTeam = forecast?.teams[side];
      return {
        name: team.name, clubHref: club ? `/football-atlas/clubs/${club.slug}` : null,
        crest: labCrest(fixture.league, [team.name, club?.name], team.logoPath),
        formation, complete: sheet ? true : team.lineupComplete,
        layout: sheet?.layout ?? (team.formation ? "shape" : "unknown"),
        statsAt:records[side]?.asOf ?? researchSnapshot.asOf,
        status, observedAt: sheet?.observedAt ?? fixture.lineupObservedAt,
        league: club?.league ?? fixture.competition, substitutes: team.substitutes ?? [],
        penalty: penaltyContext(directory, club, status === "pending" ? [] : players, kickoff, guide),
        form: club?.matches.filter(m => Date.parse(m.date) < kickoff).slice(0,5).reverse().map(m => ({
          result: m.gf === m.ga ? "D" : m.gf > m.ga ? "W" : "L", opponent: m.opponent,
          score: m.gf + "–" + m.ga, date: m.date,
        })) ?? [],
        players: players.map(player => {
          const lookupName = player.profileName ?? player.name;
          const profile = club ? researchPlayer(club, lookupName) : null;
          const nameKey = researchNameKey(lookupName);
          const domesticClaim = !profile && club?.players.some(p => [p.name,p.slug,...p.aliases].some(a => researchNameKey(a) === nameKey));
          const cupOnly = !profile && !domesticClaim ? cups?.members.filter(p => researchNameKey(p.name) === nameKey) ?? [] : [];
          const member = profile ?? (cupOnly.length === 1 ? cupOnly[0] : null);
          const identityUnconfirmed = Boolean(domesticClaim || cupOnly.length > 1);
          const key = identity(club, lookupName);
          const matches = team.players.filter(p => identity(club, p.name) === key);
          const boardPlayer = matches.length === 1 && !identityUnconfirmed ? matches[0] : null;
          const model = identityUnconfirmed || forecastTeam?.reason ? null : forecastTeam?.players.find(p => p.name === player.name);
          const probability = model?.probability;
          const fair = probability && probability > 0 && probability < 1 ? 1 / probability : null;
          const fairStatus = player.role === "GK" ? "Goalkeepers are unpriced" : identityUnconfirmed ? "Player identity unresolved"
            : forecastTeam?.reason || (fair ? (model?.limited ? "Limited player history" : "Published model forecast")
            : "No verified forecast for these lineups");
          const offers = (profile?.quotes ?? []).filter(q => exactFixture(q, fixture) && ukFootballBookLogo(q.bookmaker));
          offers.push(...scorerPrices(side, member?.slug));
          // Every bookmaker's price carried on the board for this starter. Prices at or after kickoff are dropped downstream.
          if (boardPlayer) offers.push(...boardOffers(boardPlayer, fixture));
          const atgPrices = anytimePrices(offers);
          const leagueMatches = profile?.matches.filter(m => Date.parse(m.date) < kickoff) ?? [];
          const latestLeagueAppearance = latestPlayedLeagueDate(leagueMatches, Math.min(now, kickoff));
          return {
            name: player.name, role: player.role || profile?.position || null, row: player.row, slot: player.slot,
            // Display only: the reported formation line when no row/slot pair exists. Never part of the forecast match.
            line: boardPlayer && Number.isInteger(boardPlayer.lineIndex) ? boardPlayer.lineIndex! : null,
            signal: boardPlayer && nameKeys.filter(k => k === researchNameKey(boardPlayer.name)).length === 1
              ? signalFor(signals.rows, fixture.league, fixture.kickoffUtc, boardPlayer.name) : null,
            number: player.number ?? boardPlayer?.number ?? null, image: identityUnconfirmed ? null : footballArtwork({kind:"player",name:lookupName,clubs:[team.name],date:fixture.date,league:fixture.league,size:96}) ?? localFootballPortrait(lookupName, [team.name])?.src ?? null,
            expectedMinutes: model?.minutes ?? null, penalty: guide ? guide.name === player.name : null,
            penaltyGuideHref: guide?.name === player.name ? guide.href : null,
            penaltyGuideRank: guide?.name === player.name ? guide.rank : null,
            fair, fairStatus, latestLeagueAppearance, historyVerifiedAt:records[side]?.verifiedThrough ?? null, inputThrough: model?.inputThrough ?? null,
            fairAt: fair ? forecast?.generatedAt ?? null : null, fairSnapshotAt: fair ? forecast?.publishedAt ?? null : null,
            limited: model?.limited ?? false, heldReason: model?.penaltyUnsupported ? unsupportedPenalty : null,
            href: member && club ? `/football-atlas/clubs/${club.slug}?player=${encodeURIComponent(member.slug)}#players` : null,
            identityUnconfirmed, rosterHref: identityUnconfirmed && club ? `/football-atlas/clubs/${club.slug}#players` : null,
            matches: leagueMatches,
            cupMatches: member && cups ? (cups.players[member.slug] ?? []).filter(m => Date.parse(m.date) < kickoff) : [],
            offers, atgPrices, atg: atgPrices[0] ?? null,
          };
        }),
      };
    });
  const lineupAt = teams.map(t => t.observedAt).filter((time): time is string => Boolean(time))
    .sort((a,b) => Date.parse(b) - Date.parse(a))[0] ?? null;
  const status: BoardFixture["lineupStatus"] = teams.every(t => t.status === "confirmed") ? "confirmed"
    : teams.some(t => t.status === "pending") ? "pending" : "expected";
  return {
    competition: fixture.competition, kickoff: fixture.kickoffUtc, season: researchSnapshot.season, scope,
    assessedAt: Date.now(), lineupChangedAt,
    status, lineupAt, boardAt: snapshot.generatedAt, statsAt: researchSnapshot.asOf,
    archived: archived || Date.now() >= kickoff, teams,
  };
}

export async function getClubFixtureResearch(clubSlug: string) {
  const live = await readLabBoard();
  // On the same route the current board supersedes the replay, including when kickoff changed.
  const versions = new Map<string, {fixture: BoardFixture; snapshot: DailyBoard; archived: boolean}>();
  for (const snapshot of [savedBoard, live]) {
    if (!snapshot) continue;
    for (const fixture of snapshot.fixtures) {
      versions.set(labFixtureSlug(fixture), {fixture, snapshot, archived: snapshot !== live});
    }
  }
  const fixtures = [...versions.values()].filter(({fixture}) =>
    fixture.teams.some(t => researchClubSlug(fixture.league,t.name) === clubSlug))
    .sort((a,b) => Date.parse(a.fixture.kickoffUtc) - Date.parse(b.fixture.kickoffUtc));
  const now = Date.now();
  const selected = fixtures.find(r => Date.parse(r.fixture.kickoffUtc) >= now) ?? fixtures.at(-1);
  if (!selected) return null;
  const {fixture,snapshot,archived} = selected;
  const side = fixture.teams.findIndex(t => researchClubSlug(fixture.league,t.name) === clubSlug);
  return {data:await buildFixtureResearch(fixture,snapshot,archived), side, upcoming:Date.parse(fixture.kickoffUtc)>now,
    href:labFixtureHref(fixture) + (side ? "?side=1" : "")};
}

export type FixtureResearch = NonNullable<Awaited<ReturnType<typeof getFixtureResearch>>>;
export type FixturePlayer = FixtureResearch["teams"][number]["players"][number];

/** Historical league teamsheet for the club page when it has no board fixture. */
export function lastConfirmedClubXI(slug: string) {
  if (!Object.hasOwn(confirmedLeagueXIs, slug)) return null;
  const match = confirmedLeagueXIs[slug as keyof typeof confirmedLeagueXIs];
  const club = researchClub(slug);
  if (!club || match.name !== club.name) return null;
  return {
    opponent:match.opponent, date:match.date, competition:match.competition, side:match.side,
    team:{
      name:match.name, formation:match.formation, status:"confirmed", observedAt:null,
      players:match.players.map(p => {
        const profile = researchPlayer(club,p.name);
        return {...p, row:null, slot:null, image:footballArtwork({kind:"player",name:p.name,clubs:[club.name],date:match.date,size:96}) ?? localFootballPortrait(p.name,[club.name])?.src ?? null,
          href:profile ? `/football-atlas/clubs/${slug}?player=${encodeURIComponent(profile.slug)}#players` : null};
      }),
    },
  };
}
