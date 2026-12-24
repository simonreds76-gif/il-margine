import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import { bookNote } from "@/components/return-atlas/wta-data.mjs";
import { readWtaArchive } from "@/lib/wta-archive.mjs";
import { PAGE_MINIMUM, playerDirectory, playerPage, signed } from "@/lib/atlas-player-pages.mjs";
import { countryFlag } from "@/lib/country-flag.mjs";
import { VARIANCE_RANGE } from "@/lib/variance-range.mjs";
import styles from "@/components/return-atlas/player-pages.module.css";
import wta from "@/components/return-atlas/wta-pages.module.css";

export const dynamic = "force-static";
export const revalidate = false;

const url = "https://ilmargine.bet/return-atlas/wta/players";
const title = "WTA player betting records, A to Z";
const description = `Betting returns for every active WTA player with ${PAGE_MINIMUM}+ priced main-draw matches since 2022: ROI, profit, wins and what the odds expected.`;
export const metadata: Metadata = {
  title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
  openGraph: { title, description, url, siteName: "Il Margine", locale: "en_GB", type: "website", images: ["https://ilmargine.bet/social/share-v3/tennis-atlas.png"] },
};

export default function WomensPlayersPage() {
  const data = readWtaArchive();
  const countries = new Map((data.players as { id: string; country?: string }[]).map(player => [player.id, player.country]));
  const letters = Map.groupBy(playerDirectory(data), player => player.name.normalize("NFKD")[0].toUpperCase());
  return <>
    <main className={styles.page}>
      <BreadcrumbSchema crumbs={[{ name: "Return Atlas", url: "https://ilmargine.bet/return-atlas" }, { name: "Women", url: "https://ilmargine.bet/return-atlas/wta" }, { name: "Players", url }]} />
      <nav aria-label="Breadcrumb" className={styles.breadcrumb}><Link href="/return-atlas" prefetch={false}>Return Atlas</Link><span aria-hidden="true">/</span><Link href="/return-atlas/wta" prefetch={false}>Women</Link><span aria-hidden="true">/</span><span>Players</span></nav>
      <h1>WTA player betting records</h1>
      <p className={styles.lead}>What the same stake on every match would have returned for each player with {PAGE_MINIMUM} or more priced WTA main-draw matches since {data.years[0]}. With fewer than {PAGE_MINIMUM}, the return says almost nothing, so those players have no page. Players with no WTA Tour or WTA 125 match in the last year are left out. Most of these returns are within variance, and each page shows the range. {VARIANCE_RANGE}</p>
      <p className={wta.price}><strong>Prices.</strong> {bookNote(data.book)} WTA main tour only. No model is used.</p>
      <nav className={styles.letters} aria-label="Jump to letter">{[...letters.keys()].map(letter => <a key={letter} href={`#${letter}`}>{letter}</a>)}</nav>
      {[...letters].map(([letter, players]) => <section key={letter} id={letter} className={styles.letter}>
        <h2>{letter}</h2>
        <table aria-label={`Players starting with ${letter}`}><thead><tr><th scope="col">Player</th><th scope="col">Matches</th><th scope="col" className={styles.wide}>Won–lost</th><th scope="col">Wins vs expected</th><th scope="col">ROI</th></tr></thead>
          <tbody>{players.map(player => {
            const { all } = playerPage(data, player.id), flag = countryFlag(countries.get(player.id));
            return <tr key={player.slug}><th scope="row"><span className={wta.named}>{/* eslint-disable-next-line @next/next/no-img-element */}
              {flag ? <img className={wta.flag} src={flag} alt="" width={24} height={18} loading="lazy" /> : <i />}<Link href={`/return-atlas/wta/players/${player.slug}`} prefetch={false}>{player.name}</Link></span></th><td>{all.bets}</td><td className={styles.wide}>{all.wins}–{all.losses}</td><td>{signed(all.winsAbove)}</td><td data-tone={all.profit >= 0 ? "up" : "down"}>{signed(all.roi!)}%</td></tr>;
          })}</tbody></table>
      </section>)}
      <p className={styles.note}>1 unit on the player in every finished match at the recorded price. Retirements and walkovers are void. Past results, not a forecast. 18+</p>
    </main>
    <Footer />
  </>;
}
