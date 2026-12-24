import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import ClubFixturePitch from "@/components/fair-odds-lab/ClubFixturePitch";
import { researchClub, researchSnapshot, researchMetricCatalog, researchClubMetricCatalog } from "@/lib/football-research";
import { publishedClub } from "@/lib/published-football-research";
import { slowLabReads } from "@/lib/lab-board-artifact";
import { clubRefreshSeconds } from "@/lib/club-refresh";
import { researchCupClub } from "@/lib/football-research-cups";
import { atlasPortrait, footballArtwork } from "@/lib/football-identity-artwork";
import { localFootballPortrait } from "@/lib/local-football-portrait";
import { resolveTeamLogoPath } from "@/lib/team-logos";
import ClubNextMatch, { type NextMatch } from "@/components/football-atlas/ClubNextMatch";
import fixtureBoard from "@/data/atlas-fixtures.json";
import { researchClubSlug } from "@/lib/football-research-links";
import ClubRecordPanel from "@/components/football-atlas/ClubRecordPanel";
import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import { clubRecord, signed } from "@/lib/club-records";
import ClubForm from "./ClubForm";
import styles from "./club.module.css";

type Props = { params: Promise<{ club: string }> };

export const dynamicParams = false;

type BoardFixture = { id: string; kickoff: string; league: string; home: BoardSide; away: BoardSide };
type BoardSide = { name: string; crest: string | null; providerId: string };
/** The club's next few league matches, soonest first. */
const nextMatches = (slug: string): NextMatch[] => (fixtureBoard.fixtures as unknown as BoardFixture[])
  .filter(f => [f.home, f.away].some(side => researchClubSlug(f.league, side.name) === slug)).sort((a, b) => a.kickoff.localeCompare(b.kickoff)).slice(0, 4)
  .map(f => ({ id: f.id, kickoff: f.kickoff, league: f.league, sides: [f.home, f.away].map(side => ({ name: side.name, crest: side.crest, id: side.providerId })) }));

export function generateStaticParams() {
  return researchSnapshot.clubs.map(({ slug }) => ({ club: slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const club = researchClub((await params).club);
  if (!club) return {};
  const record = clubRecord(club.slug);
  return {
    title: `${club.name} betting record, form and player stats`,
    description: record && record.bets >= 30
      ? `${club.name} returned ${signed(record.roi)}% ROI over ${record.bets} league matches at recorded odds since ${record.first?.slice(0, 4)}. See it by season, as favourite or underdog, with form, xG and line-ups.`
      : `${club.name} form, xG, line-ups, shots and player stats this season, with the betting record at recorded odds.`,
    alternates: { canonical: `/football-atlas/clubs/${club.slug}` },
  };
}

export default async function ClubPage({ params }: Props) {
  const { club: slug } = await params;
  const coming = nextMatches(slug);
  slowLabReads(clubRefreshSeconds(coming.map(match => match.kickoff)));
  const {club, asOf} = await publishedClub(slug);
  if (!club) notFound();
  const mappedCrest = footballArtwork({kind:"club", name:club.name, league:club.league, size:128});
  const crest = mappedCrest === undefined ? resolveTeamLogoPath(club.name, "all") : mappedCrest;
  const season = researchSnapshot.season.replace(/\/(\d{2})(\d{2})$/, "/$2");
  const updated = new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "Europe/London",
  }).format(new Date(asOf));
  const record = clubRecord(club.slug);
  const cup = researchCupClub(club.slug);
  const team = new Map(club.players.map(p => [p.slug, p]));
  const members = new Map([...club.players, ...(cup?.members ?? [])].map(p => [p.slug, p]));
  const players = [...members.values()].map(member => {
    const domestic = team.get(member.slug);
    const name = domestic?.name ?? member.name;
    return {
      slug: member.slug, name, position: domestic?.position || member.position,
      matches: (domestic?.matches ?? []).map(m => ({...m, competition: club.league})),
      cupMatches: cup?.players[member.slug] ?? [], domestic: Boolean(domestic),
      image: atlasPortrait(season, club.slug, member.slug) ?? footballArtwork({kind:"player", name, clubs:[club.name], league:club.league, date:asOf, size:96}) ?? localFootballPortrait(name, [club.name])?.src ?? null,
    };
  }).sort((a,b) => a.name.localeCompare(b.name,"en-GB"));

  return <>
    <main className={styles.page}>
      <BreadcrumbSchema crumbs={[{ name: "Club returns", url: "https://ilmargine.bet/football-atlas" }, { name: club.name, url: `https://ilmargine.bet/football-atlas/clubs/${club.slug}` }]} />
      <nav aria-label="Breadcrumb" className={styles.breadcrumb}>
        <Link href="/football-atlas" prefetch={false}>Club returns</Link>
        <span aria-hidden="true">/</span><span>{club.name}</span>
      </nav>
      <header className={styles.hero}>
        <div className={styles.identity}>
          {crest && <Image src={crest} alt="" width={76} height={76} unoptimized className={styles.crest} />}
          <div><p className={styles.eyebrow}>{club.league} <span>·</span> {season}</p><h1>{club.name}</h1></div>
        </div>
        <div className={styles.updated}><span>Season record</span><time dateTime={asOf}>Updated {updated}</time></div>
      </header>
      {coming.length > 0 && <ClubNextMatch matches={coming} />}
      <nav className={styles.jump} aria-label="Club profile sections">
        <a href="#club-lineup">Lineup</a><a href="#players">Player stats</a><a href="#club-form">Club form</a><a href="#results">Results</a>{record && record.bets > 0 && <a href="#betting-record">Betting record</a>}
      </nav>
      <ClubForm clubName={club.name} league={club.league} matches={club.matches.map(m => ({...m, competition: club.league}))}
        cupMatches={cup?.matches ?? []} players={players}
        playerMetrics={researchMetricCatalog} clubMetrics={researchClubMetricCatalog}
        pitch={<ClubFixturePitch clubSlug={club.slug}/>} />
      {record && record.bets > 0 && <ClubRecordPanel record={record} name={club.name} />}
    </main>
    <Footer />
  </>;
}
