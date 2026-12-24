import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import WtaOddsClient, { type OddsView } from "@/components/return-atlas/WtaOddsClient";
import { bookNote, decodeWta, WTA_BOOKS } from "@/components/return-atlas/wta-data.mjs";
import { readWtaIndex, readWtaRelease } from "@/lib/wta-archive.mjs";
import { bandTable, sideTable, splitTables } from "@/lib/wta-odds.mjs";
import { VARIANCE_RANGE } from "@/lib/variance-range.mjs";
import styles from "@/components/return-atlas/player-pages.module.css";

export const dynamic = "force-static";
export const revalidate = false;

const url = "https://ilmargine.bet/return-atlas/wta/odds";
const title = "WTA betting returns by price band";
const description = "What 1 unit on every WTA player in each price band returned at real Pinnacle and Bet365 closing prices, by season, surface, level and round.";
export const metadata: Metadata = {
  title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
  openGraph: { title, description, url, siteName: "Il Margine", locale: "en_GB", type: "website", images: ["https://ilmargine.bet/social/share-v3/tennis-atlas.png"] },
};

const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));

function views(): OddsView[] {
  const found: OddsView[] = [];
  for (const kind of ["main", "125"] as const) {
    const index = readWtaIndex(kind);
    for (const book of WTA_BOOKS) {
      if (!index.metadata.books[book]) continue;
      const data = decodeWta(index, book), tiers = kind === "main" ? undefined : {};
      found.push({ id: `${kind}-${book}`, tour: kind === "main" ? "WTA Tour" : "WTA 125", book: data.book.label, note: bookNote(data.book),
        sides: sideTable(data.matches), bands: bandTable(data.matches), splits: splitTables(data.matches, data.metadata.years, tiers) } as OddsView);
    }
  }
  return found;
}

export default function WomensOddsPage() {
  const release = readWtaRelease();
  return <>
    <main className={styles.page}>
      <BreadcrumbSchema crumbs={[{ name: "Return Atlas", url: "https://ilmargine.bet/return-atlas" }, { name: "Women", url: "https://ilmargine.bet/return-atlas/wta" }, { name: "Price bands", url }]} />
      <nav aria-label="Breadcrumb" className={styles.breadcrumb}><Link href="/return-atlas" prefetch={false}>Return Atlas</Link><span aria-hidden="true">/</span><Link href="/return-atlas/wta" prefetch={false}>Women</Link><span aria-hidden="true">/</span><span>Price bands</span></nav>
      <h1>WTA returns <span>by price</span></h1>
      <p className={styles.lead}>Every player in every finished match counts as one flat 1 unit bet at her own price. So each match gives two bets, one in each player’s band. A boundary price starts the next band: 2.50 belongs to 2.50–3.00. WTA Tour and WTA 125 are separate samples and are never added together.</p>
      <p className={styles.lead}>Wins vs expected compares the wins with what the two prices implied once the bookmaker’s margin is removed. {VARIANCE_RANGE} Rows with fewer than 30 bets are dimmed. Retirements and walkovers are void. No model is used.</p>
      <WtaOddsClient views={views()} />
      <p className={styles.note}>Results checked {day(release.checkedAt)}. Past results, not a forecast. 18+ <Link href="/return-atlas/credits" prefetch={false}>Data credits</Link></p>
    </main>
    <Footer />
  </>;
}
