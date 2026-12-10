import "server-only";
import { footballArtwork } from "./football-identity-artwork";
import { competitions, type DailyBoard, type LabBoardView, type LabFixture, type LabPlayer, type LabTeam } from "@/components/fair-odds-lab/daily-board-data";
import { savedFootballPhoto } from "@/components/fair-odds-lab/board-portraits";
import { lineupPenalty, penaltyContext, readPenaltyDirectory, readPitchPenaltyGuides } from "@/components/fair-odds-lab/lineup-penalty";
import { anytimePrices } from "./football-uk-prices";
import { boardHistory } from "@/components/fair-odds-lab/board-history";
import { boardOffers } from "./board-prices";
import { fixtureScorerPrices } from "./fixture-scorer-prices";
import { latestPlayedLeagueDate, researchPlayer, type ResearchPlayerMatch } from "./football-research";
import { researchCupClub } from "./football-research-cups";
import { researchClubSlug, researchNameKey } from "./football-research-links";
import { tacticalLineups } from "./football-tactical-lineups";
import { labCrest } from "./lab-crest";
import { labFixtureHref } from "./lab-fixture-route";
import { publishedSignals, signalFor } from "./lab-published-signals";
import { localFootballPortrait } from "./local-football-portrait";
import { publishedClub } from "./published-football-research";

const unsupportedPenalty = "This forecast assumes penalty duty the published guide does not support";

function formSummary(matches: ResearchPlayerMatch[], before: number) {
  const played = matches.filter(m => m.minutes > 0 && Date.parse(m.date) < before);
  const total = (key: "goals" | "shots" | "onTarget") => played.length && played.every(m => Number.isFinite(m[key]))
    ? played.reduce((sum, m) => sum + m[key]!, 0) : null;
  return { appearances: played.length, goals: total("goals"), shots: total("shots"), onTarget: total("onTarget") };
}

/**
 * One projection for the daily board. Fair odds stay exactly as issued on the board; positions come from the
 * same tactical record as the fixture page when it describes this exact XI; penalties come from the published guide.
 */
export async function buildLabBoardView(source: DailyBoard, asOf: number): Promise<LabBoardView> {
  const slugs = new Set(source.fixtures.flatMap(f => f.teams.map(t => researchClubSlug(f.league, t.name))).filter((s): s is string => !!s));
  const [clubs, guides, directory, signals] = await Promise.all([
    Promise.all([...slugs].map(async slug => [slug, await publishedClub(slug)] as const)).then(rows => new Map(rows)),
    readPitchPenaltyGuides().catch(() => null), readPenaltyDirectory(), publishedSignals(),
  ]);
  const fixtures = await Promise.all(source.fixtures.map(async (f): Promise<LabFixture> => {
    const readOdds = await fixtureScorerPrices(f);
    const tactics = tacticalLineups(f);
    const kickoff = Date.parse(f.kickoffUtc);
    const keys = f.teams.flatMap(t => t.players.map(p => researchNameKey(p.name)));
    const teams = f.teams.map((team, side): LabTeam => {
      const slug = researchClubSlug(f.league, team.name);
      const record = slug ? clubs.get(slug) : null;
      const club = record?.club ?? null;
      const domestic = club && (researchNameKey(club.league) === researchNameKey(f.competition) || researchClubSlug(f.competition, team.name) === club.slug);
      const cups = club && !domestic ? researchCupClub(club.slug) : null;
      const identity = (name: string) => (club && researchPlayer(club, name)?.slug) || researchNameKey(name);
      const sheet = tactics[side];
      // Coordinates are borrowed only when the tactical record names these same eleven players.
      const placed = new Map(sheet?.layout === "positioned" ? sheet.players.map(p => [identity(p.profileName ?? p.name), p] as const) : []);
      const ids = team.players.map(p => identity(p.name));
      const positioned = team.players.length === 11 && placed.size === 11 && new Set(ids).size === 11 && ids.every(id => placed.has(id));
      // Otherwise the board's own lines and slots (a projected eleven keeps its last league shape) place the players.
      const boardLines = [1, ...(team.formation || "").split("-").map(Number)];
      const boardPlaced = !positioned && team.players.length === 11 && boardLines.length > 2 && boardLines.slice(1).every(n => Number.isInteger(n) && n > 0) &&
        boardLines.reduce((a, b) => a + b, 0) === 11 && boardLines.every((n, i) => {
          const group = team.players.filter(p => p.lineIndex === i - 1);
          return group.length === n && new Set(group.map(p => p.slotIndex)).size === n &&
            group.every(p => Number.isInteger(p.slotIndex) && p.slotIndex! >= 0 && p.slotIndex! < n);
        });
      const named = f.lineupStatus !== "pending" && team.players.length === 11 ? team.players.map(p => ({ name: p.name })) : [];
      const guide = guides ? lineupPenalty(guides, club, named, kickoff) : null;
      const players = team.players.map((p, i): LabPlayer => {
        const profile = club ? researchPlayer(club, p.name) : null;
        // Prices captured with the research publication, plus every bookmaker's live price carried on the board.
        const offers = [...readOdds(side, profile?.slug), ...boardOffers(p, f)];
        const spot = positioned ? placed.get(ids[i])! : null;
        const probability = p.modelProbability;
        const unique = keys.filter(k => k === researchNameKey(p.name)).length === 1;
        // The new model's prices are checked against its own match data; other models keep the research check.
        const history = boardHistory(p, {
          latestLeagueAppearance: latestPlayedLeagueDate(profile?.matches ?? [], Math.min(asOf, kickoff)) ?? p.latestLeagueAppearance ?? null,
          historyVerifiedAt: record?.verifiedThrough ?? null,
        });
        return {
          id: p.id, name: p.name, role: p.role || profile?.position || null, number: p.number ?? null,
          form: profile ? formSummary(domestic ? profile.matches : (cups?.players[profile.slug] ?? []).filter(m => researchNameKey(m.competition) === researchNameKey(f.competition)), Math.min(asOf, kickoff)) : null,
          image: footballArtwork({kind:"player",name:p.name,clubs:[team.name],date:f.kickoffUtc,league:f.league,size:96}) ?? localFootballPortrait(p.name, [team.name])?.src ?? (savedFootballPhoto(p.photoUrl) ? p.photoUrl! : null),
          row: spot?.row ?? (boardPlaced ? p.lineIndex! : null), slot: spot?.slot ?? (boardPlaced ? p.slotIndex! : null), line: Number.isInteger(p.lineIndex) ? p.lineIndex! : null,
          expectedMinutes: p.expectedMinutes,
          fair: probability !== null && probability > 0 && probability < 1 ? 1 / probability : null,
          fairAt: p.modelGeneratedAt, fairSnapshotAt: source.generatedAt, limited: p.pricingStatus === "limited_data",
          fairStatus: p.pricingReason || undefined, inputThrough: p.inputThrough ?? null,
          latestLeagueAppearance: history.latestLeagueAppearance,
          historyVerifiedAt: history.historyVerifiedAt, atgPrices: anytimePrices(offers),
          // The guide is authoritative. A forecast that credits someone else with penalties cannot support a comparison.
          // Skipped when the guide itself could not be read: that is not evidence against the forecast.
          heldReason: guides && p.penaltyActive && guide?.name !== p.name ? unsupportedPenalty : null,
          penaltyGuideHref: guide?.name === p.name ? guide.href : null, penaltyGuideRank: guide?.name === p.name ? guide.rank : null,
          signal: unique ? signalFor(signals.rows, f.league, f.kickoffUtc, p.name) : null,
        };
      });
      return {
        name: team.name, formation: (positioned ? sheet!.formation : team.formation) || null,
        crest: labCrest(f.league, [team.name, club?.name], team.logoPath),
        status: team.players.length ? f.lineupStatus : "pending", observedAt: f.lineupObservedAt,
        players, substitutes: team.substitutes ?? [], complete: team.lineupComplete,
        clubHref: club ? `/football-atlas/clubs/${club.slug}` : null,
        penalty: penaltyContext(directory, club, named, kickoff, guide),
      };
    });
    return { id: f.id, href: labFixtureHref(f), league: f.league, competition: f.competition, date: f.date, kickoffUtc: f.kickoffUtc,
      lineupStatus: f.lineupStatus, lineupSource: f.lineupSource ?? null, lineupObservedAt: f.lineupObservedAt, lineupChangedAt: f.lineupChangedAt, teams };
  }));
  // Kick-off order first; the client groups by date and competition without reordering matches.
  fixtures.sort((a, b) => Date.parse(a.kickoffUtc) - Date.parse(b.kickoffUtc) || a.competition.localeCompare(b.competition) || a.teams[0].name.localeCompare(b.teams[0].name));
  const leagueImages = Object.fromEntries(competitions.map(([league, name]) => [
    league, footballArtwork({ kind: "league", name, league, size: 64 }) ?? "/league-logos/" + league + ".png",
  ]));
  return { leagueImages, generatedAt: source.generatedAt, signalsIssuedAt: signals.issuedAt, fixtures };
}
