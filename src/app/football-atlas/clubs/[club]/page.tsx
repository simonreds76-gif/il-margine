import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import { researchClub, researchSnapshot } from "@/lib/football-research";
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
    description: `Explore ${club.name} league results, expected goals, home and away form and player appearances.`,
    alternates: { canonical: `/football-atlas/clubs/${club.slug}` },
  };
}

export default async function ClubPage({ params }: Props) {
  const club = researchClub((await params).club);
  if (!club) notFound();
  const crest = resolveTeamLogoPath(club.name, "all");
  const season = researchSnapshot.season.replace(/\/(\d{2})(\d{2})$/, "/$2");
  const updated = new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "Europe/London",
  }).format(new Date(researchSnapshot.asOf));
  const players = club.players.map(({ slug, name, position, matches }) => ({ slug, name, position, matches }));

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
        <div className={styles.updated}><span>Season record</span><time dateTime={researchSnapshot.asOf}>Updated {updated}</time></div>
      </header>
      <nav className={styles.jump} aria-label="Club profile sections">
        <a href="#club-form">Club form</a><a href="#results">Match log</a><a href="#players">Player form</a>
      </nav>
      <ClubForm clubName={club.name} matches={club.matches} players={players} />
    </main>
    <Footer />
  </>;
}
