import "server-only";
import { readLabBoard } from "./lab-board-artifact";
import { labFixtureSlug, labFixtureHref } from "./lab-fixture-route";
import type { FixtureCard } from "@/components/football-atlas/fixtures/types";
import { researchClubSlug, researchNameKey } from "./football-research-links";
import { researchClub, researchPlayer, researchSnapshot } from "./football-research";
import type { ResearchQuote } from "./football-research";
import { isDailyBoard, type BoardFixture, type DailyBoard } from "@/components/fair-odds-lab/daily-board-data";
import { localFootballPortrait } from "./local-football-portrait";
import archive from "@/data/football-lab-replay.json";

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
  if (!fixture || !snapshot) return null;
  const kickoff = Date.parse(fixture.kickoffUtc);
  return {
    competition: fixture.competition, kickoff: fixture.kickoffUtc, season: researchSnapshot.season,
    status: fixture.lineupStatus, lineupAt: fixture.lineupObservedAt,
    boardAt: snapshot.generatedAt, statsAt: researchSnapshot.asOf, archived: !liveFixture,
    teams: fixture.teams.map(team => {
      const clubSlug = researchClubSlug(fixture.league, team.name);
      const club = clubSlug ? researchClub(clubSlug) : null;
      return {
        name: team.name, clubHref: club ? `/football-atlas/clubs/${club.slug}` : null,
        crest: team.logoPath?.startsWith("/team-logos/") ? team.logoPath : null,
        formation: team.formation || null, complete: team.lineupComplete,
        form: club?.matches.filter(m => Date.parse(m.date) < kickoff).slice(0,5).reverse().map(m => ({
          result: m.gf === m.ga ? "D" : m.gf > m.ga ? "W" : "L", opponent: m.opponent,
          score: m.gf + "–" + m.ga, date: m.date,
        })) ?? [],
        players: team.players.map(player => {
          const profile = club ? researchPlayer(club, player.name) : null;
          const offers = profile?.quotes.filter(q => exactFixture(q, fixture)) ?? [];
          if (player.bookmakerOdds && player.bookmakerOdds > 1 && player.priceCapturedAt && Date.parse(player.priceCapturedAt) < kickoff) {
            offers.push({ fixture: fixture.teams.map(t => t.name).join(" v "), kickoff: fixture.kickoffUtc,
              market: "Anytime goalscorer", line: null, side: "To score", bookmaker: "Bet365",
              decimal: player.bookmakerOdds, capturedAt: player.priceCapturedAt });
          }
          return {
            name: player.name, role: player.role || profile?.position || null, row: player.lineIndex ?? null,
            number: player.number ?? null, image: localFootballPortrait(player.name, [team.name])?.src ?? null,
            expectedMinutes: player.expectedMinutes, penalty: player.penaltyActive,
            fair: player.modelProbability && player.modelProbability > 0 && player.modelProbability < 1 ? 1 / player.modelProbability : null,
            fairAt: player.modelGeneratedAt, limited: player.pricingStatus === "limited_data",
            href: profile && club ? `/football-atlas/clubs/${club.slug}?player=${encodeURIComponent(profile.slug)}#players` : null,
            matches: profile?.matches.filter(m => Date.parse(m.date) < kickoff) ?? [], offers,
          };
        }),
      };
    }),
  };
}

export type FixtureResearch = NonNullable<Awaited<ReturnType<typeof getFixtureResearch>>>;
export type FixturePlayer = FixtureResearch["teams"][number]["players"][number];
