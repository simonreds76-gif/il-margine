import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import ClubFixturePitch from "@/components/fair-odds-lab/ClubFixturePitch";
import { researchClub, researchSnapshot, researchMetricCatalog, researchClubMetricCatalog } from "@/lib/football-research";
import { publishedClub } from "@/lib/published-football-research";
import { researchCupClub } from "@/lib/football-research-cups";
import { atlasPortrait, footballArtwork } from "@/lib/football-identity-artwork";
import { localFootballPortrait } from "@/lib/local-football-portrait";
import { resolveTeamLogoPath } from "@/lib/team-logos";
import ClubForm from "./ClubForm";
import styles from "./club.module.css";

type Props = { params: Promise<{ club: string }> };

export const dynamicParams = false;

export function generateStaticParams() {
  return researchSnapshot.clubs.map(({ slug }) => ({ club: slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const club = researchClub((await params).club);
  if (!club) return {};
  return {
    title: `${club.name} club form and player stats`,
    description: `Explore ${club.name} lineups, home and away results, shots, expected goals and player appearances by competition.`,
    alternates: { canonical: `/football-atlas/clubs/${club.slug}` },
  };
}

export default async function ClubPage({ params }: Props) {
  const {club, asOf} = await publishedClub((await params).club);
  if (!club) notFound();
  const mappedCrest = footballArtwork({kind:"club", name:club.name, league:club.league, size:128});
  const crest = mappedCrest === undefined ? resolveTeamLogoPath(club.name, "all") : mappedCrest;
  const season = researchSnapshot.season.replace(/\/(\d{2})(\d{2})$/, "/$2");
  const updated = new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "Europe/London",
  }).format(new Date(asOf));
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
      <nav aria-label="Breadcrumb" className={styles.breadcrumb}>
        <Link href="/football-atlas/fixtures">Football Matchday</Link>
        <span aria-hidden="true">/</span><span>Club profile</span>
      </nav>
      <header className={styles.hero}>
        <div className={styles.identity}>
          {crest && <Image src={crest} alt="" width={76} height={76} unoptimized className={styles.crest} />}
          <div><p className={styles.eyebrow}>{club.league} <span>·</span> {season}</p><h1>{club.name}</h1></div>
        </div>
        <div className={styles.updated}><span>Season record</span><time dateTime={asOf}>Updated {updated}</time></div>
      </header>
      <nav className={styles.jump} aria-label="Club profile sections">
        <a href="#club-lineup">Lineup</a><a href="#players">Player stats</a><a href="#club-form">Club form</a><a href="#results">Results</a>
      </nav>
      <ClubForm clubName={club.name} league={club.league} matches={club.matches.map(m => ({...m, competition: club.league}))}
        cupMatches={cup?.matches ?? []} players={players}
        playerMetrics={researchMetricCatalog} clubMetrics={researchClubMetricCatalog}
        pitch={<ClubFixturePitch clubSlug={club.slug}/>} />
    </main>
    <Footer />
  </>;
}
