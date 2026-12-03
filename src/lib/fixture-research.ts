import "server-only";
import { readLabBoard } from "./lab-board-artifact";
import { labFixtureSlug, labFixtureHref } from "./lab-fixture-route";
import type { FixtureCard } from "@/components/football-atlas/fixtures/types";
import { researchClubSlug, researchNameKey } from "./football-research-links";
import { researchClub, researchPlayer, researchSnapshot } from "./football-research";
import type { ResearchClub, ResearchQuote } from "./football-research";
import { isDailyBoard, type BoardFixture, type DailyBoard } from "@/components/fair-odds-lab/daily-board-data";
import { localFootballPortrait } from "./local-football-portrait";
import archive from "@/data/football-lab-replay.json";
import { tacticalLineups } from "./football-tactical-lineups";
import { researchCupClub } from "./football-research-cups";
import confirmedLeagueXIs from "@/data/football-confirmed-league-lineups.json";
import { bestAnytimePrice, ukFootballBookLogo } from "./football-uk-prices";
import { fixtureScorerPrices } from "./fixture-scorer-prices";
import { lineupPenalty, readPitchPenaltyGuides } from "@/components/fair-odds-lab/lineup-penalty";

const savedBoard: DailyBoard | null = isDailyBoard(archive) ? archive : null;

function clubKey(league: string, name: string) {
  return researchClubSlug(league, name) ?? researchNameKey(name);
}

export function matchdayResearchLinks(fixtures: FixtureCard[]): Record<string,string> {
  if (!savedBoard) return {};
  const result: Record<string,string> = {};
  for (const f of fixtures) {
    const lookup = [f.home, f.away].map(c => researchClubSlug(f.league,c.name));
    if (lookup.some(slug => !slug)) continue;
    const matches = savedBoard.fixtures.filter(b => Date.parse(b.kickoffUtc) === Date.parse(f.kickoff) &&
      b.teams.every((t,i) => researchClubSlug(b.league,t.name) === lookup[i]));
    if (matches.length === 1) result[f.id] = labFixtureHref(matches[0]);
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
  const scorerPrices = fixtureScorerPrices(fixture);
  const guides = await readPitchPenaltyGuides();
  const squads = fixture.teams.map((team, side) => {
      const clubSlug = researchClubSlug(fixture.league, team.name);
      const club = clubSlug ? researchClub(clubSlug) : null;
      const sheet = tactics[side];
      const names = new Set(team.players.map(p => identity(club,p.name)));
      const same = !sheet || (sheet.players.length === names.size && sheet.status === fixture.lineupStatus &&
        sheet.players.every(p => names.has(identity(club,p.profileName ?? p.name))) && (!team.formation || team.formation === sheet.formation));
      return {team, club, sheet, same};
  });
  // Playing-time, scorer and penalty estimates were made for the board's original pair of XIs.
  const canUseModel = squads.every(s => s.same);
  const teams = squads.map(({team,club,sheet},side) => {
      const cups = club ? researchCupClub(club.slug) : null;
      const status = sheet?.status ?? (team.players.length ? fixture.lineupStatus : "pending");
      const players = sheet?.players ?? team.players.map(p => ({
        name:p.name, profileName:undefined, role:p.role, number:p.number, row:null, slot:null,
      }));
      const guide = lineupPenalty(guides,club,players,kickoff);
      return {
        name: team.name, clubHref: club ? `/football-atlas/clubs/${club.slug}` : null,
        crest: team.logoPath?.startsWith("/team-logos/") ? team.logoPath : null,
        formation: sheet?.formation || team.formation || null, complete: sheet ? true : team.lineupComplete,
        layout: sheet?.layout ?? (team.formation ? "shape" : "unknown"),
        status, observedAt: sheet?.observedAt ?? fixture.lineupObservedAt,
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
          const model = canUseModel ? boardPlayer : null;
          const offers = (profile?.quotes ?? []).filter(q => exactFixture(q, fixture) && ukFootballBookLogo(q.bookmaker));
          offers.push(...scorerPrices(side, member?.slug));
          if (boardPlayer?.bookmakerOdds && boardPlayer.bookmakerOdds > 1 && boardPlayer.priceCapturedAt && Date.parse(boardPlayer.priceCapturedAt) < kickoff) {
            offers.push({ fixture: fixture.teams.map(t => t.name).join(" v "), kickoff: fixture.kickoffUtc,
              market: "Anytime goalscorer", line: null, side: "To score", bookmaker: "Bet365",
              decimal: boardPlayer.bookmakerOdds, capturedAt: boardPlayer.priceCapturedAt });
          }
          return {
            name: player.name, role: player.role || profile?.position || null, row: player.row, slot: player.slot,
            number: player.number ?? boardPlayer?.number ?? null, image: identityUnconfirmed ? null : localFootballPortrait(lookupName, [team.name])?.src ?? null,
            expectedMinutes: model?.expectedMinutes ?? null, penalty: model?.penaltyActive ?? null,
            penaltyGuideHref: guide?.name === player.name ? guide.href : null,
            penaltyGuideRank: guide?.name === player.name ? guide.rank : null,
            fair: model?.modelProbability && model.modelProbability > 0 && model.modelProbability < 1 ? 1 / model.modelProbability : null,
            fairAt: model?.modelGeneratedAt ?? null, limited: model?.pricingStatus === "limited_data",
            href: member && club ? `/football-atlas/clubs/${club.slug}?player=${encodeURIComponent(member.slug)}#players` : null,
            identityUnconfirmed, rosterHref: identityUnconfirmed && club ? `/football-atlas/clubs/${club.slug}#players` : null,
            matches: profile?.matches.filter(m => Date.parse(m.date) < kickoff) ?? [],
            cupMatches: member && cups ? (cups.players[member.slug] ?? []).filter(m => Date.parse(m.date) < kickoff) : [],
            offers, atg: bestAnytimePrice(offers),
          };
        }),
      };
    });
  const lineupAt = teams.map(t => t.observedAt).filter((time): time is string => Boolean(time))
    .sort((a,b) => Date.parse(b) - Date.parse(a))[0] ?? null;
  const status: BoardFixture["lineupStatus"] = teams.every(t => t.status === "confirmed") ? "confirmed"
    : teams.some(t => t.status === "pending") ? "pending" : "expected";
  return {
    competition: fixture.competition, kickoff: fixture.kickoffUtc, season: researchSnapshot.season,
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
        return {...p, row:null, slot:null, image:localFootballPortrait(p.name,[club.name])?.src ?? null,
          href:profile ? `/football-atlas/clubs/${slug}?player=${encodeURIComponent(profile.slug)}#players` : null};
      }),
    },
  };
}
