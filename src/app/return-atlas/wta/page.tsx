import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import frame from "@/components/ResearchPage.module.css";
import AtlasTourLinks from "@/components/return-atlas/AtlasTourLinks";
import WtaAtlasClient from "@/components/return-atlas/WtaAtlasClient";
import WtaCoverage, { type WtaTour } from "@/components/return-atlas/WtaCoverage";
import styles from "@/components/return-atlas/wta-pages.module.css";
import pages from "@/components/return-atlas/player-pages.module.css";
import { readWtaArchive, readWtaRelease } from "@/lib/wta-archive.mjs";
import { PAGE_MINIMUM, playerDirectory } from "@/lib/atlas-player-pages.mjs";
import { studioMetadata } from "@/lib/share-studio-metadata";
import "@/app/return-atlas/return-atlas.css";
import "@/app/return-atlas/profit-chart.css";

export const dynamic = "force-static";
export const revalidate = false;

const title = "Women’s Return Atlas: WTA & WTA 125 Player ROI";
const description = "Historical WTA Tour and WTA 125 player returns at real Pinnacle and Bet365 closing prices. Back or oppose any player, by season, surface, level and odds range.";
const url = "https://ilmargine.bet/return-atlas/wta";
export const metadata: Metadata = { title, description, alternates: { canonical: url }, robots: { index: true, follow: true }, ...studioMetadata("tennis-atlas") };

const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T12:00:00Z"));

export default function WomensReturnAtlasPage() {
  const release = readWtaRelease(), main = release.tours.main as WtaTour & { indexUrl: string }, lower = release.tours["125"] as WtaTour & { indexUrl: string };
  const directory = playerDirectory(readWtaArchive());
  const links = Object.fromEntries(directory.map(player => [player.id, player.slug]));
  const newest = directory.reduce((last, player) => player.last > last ? player.last : last, "");
  const featured = directory.filter(player => player.last.slice(0, 4) === newest.slice(0, 4)).toSorted((a, b) => b.bets - a.bets).slice(0, 24).toSorted((a, b) => a.name.localeCompare(b.name, "en-GB"));
  return <div className="min-h-screen bg-[#0f1117] text-slate-100">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({
      "@context": "https://schema.org", "@type": "WebApplication", "@id": `${url}#application`, name: "Return Atlas Women’s Tennis", url, description,
      applicationCategory: "SportsApplication", operatingSystem: "Web", isAccessibleForFree: true, publisher: { "@type": "Organization", name: "Il Margine", url: "https://ilmargine.bet" },
    }) }} />
    <main className={`return-atlas ${frame.page}`} data-look="ledger">
      <AtlasPageHeader edition="tennis" description="Women’s tennis. Compare player returns on the WTA Tour or at WTA 125 events, at real closing prices. No model is used.">
        <AtlasTourLinks current="women" />
        <details className={frame.help}><summary>How it works &amp; coverage</summary>
          <p>Finished main-draw singles with a price for both players. One unit per match. Retirements and walkovers are void. Qualifying, United Cup, Billie Jean King Cup, the Olympics and ITF events are left out.</p>
          <p>WTA Tour and WTA 125 are two separate samples. They are never added together. Results checked {day(release.checkedAt)}.</p>
          <a href="#coverage">See the books, dates and cover ↓</a></details>
      </AtlasPageHeader>
      <WtaAtlasClient tours={{ main: { indexUrl: main.indexUrl, books: main.books }, "125": { indexUrl: lower.indexUrl, books: lower.books } }} pages={links} checkedAt={release.checkedAt} />
      <nav className={styles.pages} aria-label="More women’s returns">
        <Link href="/return-atlas/wta/players" prefetch={false}><strong>Players A to Z →</strong><small>One page for each active player with {PAGE_MINIMUM} or more priced main-tour matches.</small></Link>
        <Link href="/return-atlas/wta/tournaments" prefetch={false}><strong>Tournaments →</strong><small>Favourites against underdogs at each event, over its last three and five editions.</small></Link>
        <Link href="/return-atlas/wta/odds" prefetch={false}><strong>Price bands →</strong><small>What backing every player in a price band returned, by season, surface, level and round.</small></Link>
      </nav>
      <section className={pages.links} aria-labelledby="wta-player-pages">
        <h2 id="wta-player-pages">Betting record by player</h2>
        <p>Returns by surface, season, opponent, tournament and price, at the Pinnacle price on the WTA main tour.</p>
        <ul>{featured.map(player => <li key={player.slug}><Link href={`/return-atlas/wta/players/${player.slug}`} prefetch={false}>{player.name}</Link></li>)}</ul>
        <Link className={pages.more} href="/return-atlas/wta/players" prefetch={false}>Every active player with {PAGE_MINIMUM}+ matches, A to Z →</Link>
      </section>
      <section className="atlas-about" aria-label="About the women’s Return Atlas" id="coverage">
        <p className="about-eyebrow">THE RECORD BEHIND THE RETURNS</p>
        <h2>Which prices, which dates, how much is covered</h2>
        <p className="about-intro">Every number on the women’s pages comes from a real result and a real price for both players. There is no model and no forecast here. Each table names its bookmaker.</p>
        <dl className="about-numbers">
          <div><dt>WTA Tour matches with a price</dt><dd>{main.matches.toLocaleString("en-GB")}</dd></div>
          <div><dt>WTA 125 matches with a price</dt><dd>{lower.matches.toLocaleString("en-GB")}</dd></div>
          <div><dt>Seasons covered</dt><dd>{main.years[0]}–{main.years.at(-1)}</dd></div>
        </dl>
        <h3>WTA Tour: Grand Slams, WTA 1000, WTA 500, WTA 250 and the WTA Finals</h3>
        <WtaCoverage tour={main} />
        <h3 style={{ marginTop: 28 }}>WTA 125</h3>
        <WtaCoverage tour={lower} />
        <details><summary>Why are some matches missing a price?</summary><p>A price is used only when the event, round, both players and the score all agree with the result on file. If anything is unclear the match is left out and counted above, never guessed. Some 2024 tournaments have no price at the first source, so their Pinnacle price comes from Tennis-Data, which gives no clock time. Tennis-Data’s Pinnacle prices stop on 14 January 2026, so a few 2026 events have a Bet365 price only.</p></details>
        <details><summary>How is ROI calculated?</summary><p>ROI is profit divided by stakes. At 1 unit a match, a win at 2.50 makes 1.50 units and a loss costs 1 unit. The price is the one recorded for the side you pick.</p></details>
        <details><summary>Is a high ROI skill or luck?</summary><p>Usually luck. Each record compares the wins with the wins the two prices implied once the bookmaker’s margin is taken out. From 30 bets it also shows a variance range. A return inside that range is no stronger than chance would explain.</p></details>
        <details><summary>Are these Il Margine’s tips?</summary><p>No. This is a record of what happened at real prices. It does not predict future profit.</p></details>
        <p className="about-note">Past returns describe what happened. They do not predict future profits. 18+</p>
        <Link href="/return-atlas/credits" prefetch={false}>Data credits →</Link>
      </section>
    </main>
    <Footer />
  </div>;
}
