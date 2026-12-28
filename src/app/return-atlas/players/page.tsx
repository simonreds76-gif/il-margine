import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import { readAtlasArchive } from "@/lib/atlas-player-archive.mjs";
import { PAGE_MINIMUM, playerDirectory, playerPage, seasonRanking, signed } from "@/lib/atlas-player-pages.mjs";
import { rangeLabel, VARIANCE_RANGE } from "@/lib/variance-range.mjs";
import styles from "@/components/return-atlas/player-pages.module.css";

export const dynamic = "force-static";
export const revalidate = false;

const { year, players: ranked } = seasonRanking(readAtlasArchive());
const title = `Most Profitable ATP Players to Bet On in ${year}`;
const description = `Which ATP players made a profit for bettors in ${year} and which lost the most, plus the betting record of every active player with ${PAGE_MINIMUM}+ matches since 2021.`;
export const metadata: Metadata = {
  title, description, alternates: { canonical: "https://ilmargine.bet/return-atlas/players" }, robots: { index: true, follow: true },
  openGraph: { title, description, url: "https://ilmargine.bet/return-atlas/players", siteName: "Il Margine", locale: "en_GB", type: "website", images: ["https://ilmargine.bet/social/share-v3/tennis-atlas.png"] },
};

export default function PlayersPage() {
  const data = readAtlasArchive();
  const letters = Map.groupBy(playerDirectory(data), player => player.name.normalize("NFKD")[0].toUpperCase());
  return <>
    <main className={styles.page}>
      <BreadcrumbSchema crumbs={[{ name: "Return Atlas", url: "https://ilmargine.bet/return-atlas" }, { name: "Players", url: "https://ilmargine.bet/return-atlas/players" }]} />
      <PageHeading title="Most profitable ATP players to bet on" icon="players" trail={[{ href: "/return-atlas", label: "Return Atlas" }]} crumb="Players"><p>{ranked[0].name} led {year}: 1u on every match returned {signed(ranked[0].season.profit)}u from {ranked[0].season.bets} matches. Below are the best and worst of the year, then the record of every active player.</p></PageHeading>
      {[{ label: `Best to back in ${year}`, rows: ranked.slice(0, 15) }, { label: `Worst to back in ${year}`, rows: ranked.slice(-10).reverse() }].map(({ label, rows }) => <section key={label} className={styles.letter}>
        <h2>{label}</h2>
        <table aria-label={label}><thead><tr><th scope="col">Player</th><th scope="col" className={styles.wide}>Matches</th><th scope="col" className={styles.wide}>Won and lost</th><th scope="col">Profit</th><th scope="col">ROI</th><th scope="col">Since {data.years[0]}</th></tr></thead>
          <tbody>{rows.map(({ name, slug, season, all }) => <tr key={slug}><th scope="row"><Link href={`/return-atlas/players/${slug}`} prefetch={false}>{name}</Link>{season.luck.position !== "inside" && <small>{rangeLabel[season.luck.position as "above" | "below"]}</small>}</th><td className={styles.wide}>{season.bets}</td><td className={styles.wide}>{season.wins}–{season.losses}</td><td data-tone={season.profit >= 0 ? "up" : "down"}>{signed(season.profit)}u</td><td data-tone={season.profit >= 0 ? "up" : "down"}>{signed(season.roi)}%</td><td data-tone={all.profit >= 0 ? "up" : "down"}>{signed(all.roi)}%</td></tr>)}</tbody></table>
      </section>)}
      <p className={styles.note}>Ranked by profit, from the {ranked.length} players with {PAGE_MINIMUM} or more priced matches in {year}, to {new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${data.through}T12:00:00Z`))}. With this many players, about {Math.round(ranked.length * .05)} finish outside their variance range by chance alone.</p>
      <h2 className={styles.every}>Every player, A to Z</h2>
      <p className={styles.lead}>Every player still on tour with {PAGE_MINIMUM} or more priced ATP main-draw matches since {data.years[0]}. With fewer than {PAGE_MINIMUM}, the return says almost nothing, so those players have no page. Players who have retired, or not played on the ATP or Challenger Tour for a year, are left out. Most of these returns are within variance, and each page shows the range. {VARIANCE_RANGE}</p>
      <nav className={styles.letters} aria-label="Jump to letter">{[...letters.keys()].map(letter => <a key={letter} href={`#${letter}`}>{letter}</a>)}</nav>
      {[...letters].map(([letter, players]) => <section key={letter} id={letter} className={styles.letter}>
        <h2>{letter}</h2>
        <table aria-label={`Players starting with ${letter}`}><thead><tr><th scope="col">Player</th><th scope="col">Matches</th><th scope="col" className={styles.wide}>Won and lost</th><th scope="col">Wins vs expected</th><th scope="col">ROI</th></tr></thead>
          <tbody>{players.map(player => {
            const { all } = playerPage(data, player.id);
            return <tr key={player.slug}><th scope="row"><Link href={`/return-atlas/players/${player.slug}`} prefetch={false}>{player.name}</Link></th><td>{all.bets}</td><td className={styles.wide}>{all.wins}–{all.losses}</td><td>{signed(all.winsAbove)}</td><td data-tone={all.profit >= 0 ? "up" : "down"}>{signed(all.roi!)}%</td></tr>;
          })}</tbody></table>
      </section>)}
      <p className={styles.note}>1 unit on the player in every completed match at recorded odds. Past results, not a forecast. 18+</p>
    </main>
    <Footer />
  </>;
}
