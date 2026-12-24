import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import { bookNote, WTA_TIERS } from "@/components/return-atlas/wta-data.mjs";
import { SURFACES } from "@/components/return-atlas/atlas-view.mjs";
import { readWtaIndex, readWtaRelease } from "@/lib/wta-archive.mjs";
import { BAND_MINIMUM, COVER_MINIMUM, tournamentReturns } from "@/lib/wta-tournaments.mjs";
import { signed } from "@/lib/atlas-player-pages.mjs";
import styles from "@/components/return-atlas/player-pages.module.css";
import wta from "@/components/return-atlas/wta-pages.module.css";

export const dynamic = "force-static";
export const revalidate = false;

const url = "https://ilmargine.bet/return-atlas/wta/tournaments";
const title = "WTA tournament betting returns: favourites vs underdogs";
const description = "What backing every favourite or every underdog returned at each WTA and WTA 125 tournament, at real bookmaker prices, over its last three and five editions.";
export const metadata: Metadata = {
  title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
  openGraph: { title, description, url, siteName: "Il Margine", locale: "en_GB", type: "website", images: ["https://ilmargine.bet/social/share-v3/tennis-atlas.png"] },
};

const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));

type Side = { wins: number; losses: number; stake: number; profit: number; roi: number | null };
type Sums = { paired: number; pickems: number; bettable: number; favourite: Side; underdog: Side };
type Edition = Sums & { id: string; year: number; event: string; completed: number; void: number; priced: number; coveragePct: number; status: string; reason: string | null };
type Window = { years: number[]; chosen: number[]; completed: number; pool: Sums & { coveragePct: number | null }; bands: (Sums & { label: string; showRoi: boolean })[] };
type Family = { id: string; name: string; surface: keyof typeof SURFACES; level: string; events: string[]; editions: Edition[]; windows: Record<3 | 5, Window>; latest: number };

const roi = (side: Side, enough = true) => side.stake && enough ? <span data-tone={side.profit >= 0 ? "up" : "down"}>{signed(side.roi!)}%</span> : <span className={wta.quiet}>Too few</span>;
const record = (side: Side) => `${side.wins}–${side.losses}`;

function FamilyRow({ family, other }: { family: Family; other?: Family }) {
  const three = family.windows[3], five = family.windows[5], enough = three.pool.bettable >= BAND_MINIMUM;
  return <details className={wta.family}>
    <summary><span style={{ textAlign: "left" }}><b>{family.name}</b><small>{SURFACES[family.surface]} · {three.years.length ? three.years.join(", ") : "no edition pooled"}</small></span>
      <span>{three.pool.bettable || "–"}</span><span>{roi(three.pool.favourite, enough)}</span><span>{roi(three.pool.underdog, enough)}</span></summary>
    <div className={wta.familyBody}>
      {family.events.length > 1 && <p className={wta.quiet}>Same event under these names: {family.events.join("; ")}.</p>}
      <h4>Pooled editions, Pinnacle price</h4>
      <table><thead><tr><th scope="col">Editions</th><th scope="col">Matches</th><th scope="col">Favourites won–lost</th><th scope="col">Favourite ROI</th><th scope="col">Underdog ROI</th></tr></thead>
        <tbody>{([[3, three], [5, five]] as const).map(([size, pool]) => <tr key={size}><th scope="row">Last {size}{pool.years.length ? `: ${pool.years.join(", ")}` : ""}</th><td>{pool.pool.bettable}</td>
          <td>{record(pool.pool.favourite)}</td><td>{roi(pool.pool.favourite, pool.pool.bettable >= BAND_MINIMUM)}</td><td>{roi(pool.pool.underdog, pool.pool.bettable >= BAND_MINIMUM)}</td></tr>)}
          {other && <tr><th scope="row">Last 3 at Bet365{other.windows[3].years.length ? `: ${other.windows[3].years.join(", ")}` : ""}</th><td>{other.windows[3].pool.bettable}</td><td>{record(other.windows[3].pool.favourite)}</td>
            <td>{roi(other.windows[3].pool.favourite, other.windows[3].pool.bettable >= BAND_MINIMUM)}</td><td>{roi(other.windows[3].pool.underdog, other.windows[3].pool.bettable >= BAND_MINIMUM)}</td></tr>}</tbody></table>
      <h4>Last five by the favourite’s price</h4>
      <table><thead><tr><th scope="col">Favourite’s price</th><th scope="col">Matches</th><th scope="col">Favourite ROI</th><th scope="col">Underdog ROI</th></tr></thead>
        <tbody>{five.bands.map(band => <tr key={band.label}><th scope="row">{band.label}</th><td>{band.bettable}</td><td>{roi(band.favourite, band.showRoi)}</td><td>{roi(band.underdog, band.showRoi)}</td></tr>)}</tbody></table>
      <h4>Every edition</h4>
      <table><thead><tr><th scope="col">Edition</th><th scope="col">Priced / finished</th><th scope="col">Favourite ROI</th><th scope="col">Underdog ROI</th><th scope="col">In the pool</th></tr></thead>
        <tbody>{family.editions.toReversed().map(e => <tr key={e.id} data-small={e.status !== "included" || undefined}><th scope="row">{e.year}<small>{e.event}</small></th>
          <td>{e.priced} / {e.completed}</td><td>{roi(e.favourite)}</td><td>{roi(e.underdog)}</td><td>{e.status === "included" ? "Yes" : e.reason}</td></tr>)}</tbody></table>
    </div>
  </details>;
}

function Group({ title, families, others }: { title: string; families: Family[]; others?: Map<string, Family> }) {
  if (!families.length) return null;
  return <section aria-label={title}>
    <h3 className={wta.levelTitle}>{title}</h3>
    <div className={wta.familyHead}><span>Tournament</span><span>Matches, last 3</span><span>Favourite ROI</span><span>Underdog ROI</span><span /></div>
    {families.map(family => <FamilyRow key={family.id} family={family} other={others?.get(family.id)} />)}
  </section>;
}

export default function WomensTournamentsPage() {
  const release = readWtaRelease(), main = readWtaIndex("main"), lower = readWtaIndex("125");
  const tour = tournamentReturns(main, "pinnacle", release.checkedAt) as Family[], second = tournamentReturns(lower, "pinnacle", release.checkedAt) as Family[];
  const bet365 = new Map((tournamentReturns(main, "bet365", release.checkedAt) as Family[]).map(family => [family.id, family]));
  const newest = Math.max(...main.metadata.years), recent = (family: Family) => family.latest >= newest - 1;
  return <>
    <main className={styles.page}>
      <BreadcrumbSchema crumbs={[{ name: "Return Atlas", url: "https://ilmargine.bet/return-atlas" }, { name: "Women", url: "https://ilmargine.bet/return-atlas/wta" }, { name: "Tournaments", url }]} />
      <nav aria-label="Breadcrumb" className={styles.breadcrumb}><Link href="/return-atlas" prefetch={false}>Return Atlas</Link><span aria-hidden="true">/</span><Link href="/return-atlas/wta" prefetch={false}>Women</Link><span aria-hidden="true">/</span><span>Tournaments</span></nav>
      <h1>WTA tournament <span>returns</span></h1>
      <p className={styles.lead}>Two flat bets on the same matches at each event: 1 unit on every favourite, and 1 unit on every underdog. The favourite is the player with the shorter price. Equal prices are in neither. Open a tournament to see every edition.</p>
      <section className={styles.panel} aria-labelledby="rules"><h2 id="rules">How to read it</h2>
        <p>The headline pools the last three finished editions, whatever they returned. An edition joins the pool only if {COVER_MINIMUM}% or more of its finished matches have a price. A rejected edition is not replaced by an older one. Two editions in one year are shown but not pooled. Different surfaces and different cities are never pooled. Under {BAND_MINIMUM} matches we show counts, not an ROI.</p>
        <p>Retirements and walkovers are void. Qualifying is left out. Three to five editions is a small sample: these numbers describe the past and do not predict the next edition. No model is used.</p>
        <p className={wta.price}><strong>WTA Tour prices.</strong> {bookNote(main.metadata.books.pinnacle)}</p>
        <p className={wta.price}><strong>WTA 125 prices.</strong> {bookNote(lower.metadata.books.pinnacle)}</p>
      </section>
      <h2 className={wta.tourTitle}>WTA Tour</h2>
      {Object.entries(WTA_TIERS).map(([level, label]) => <Group key={level} title={label} families={tour.filter(family => family.level === level && recent(family))} others={bet365} />)}
      <Group title="No edition in the last two seasons" families={tour.filter(family => !recent(family))} others={bet365} />
      <h2 className={wta.tourTitle}>WTA 125</h2>
      <p className={styles.lead}>A separate sample from the main tour. Pinnacle closing prices only. Cover is thinner here, so more editions fall under the {COVER_MINIMUM}% rule.</p>
      <Group title="Played in the last two seasons" families={second.filter(recent)} />
      <Group title="No edition in the last two seasons" families={second.filter(family => !recent(family))} />
      <p className={styles.note}>Results checked {day(release.checkedAt)}. Past results, not a forecast. 18+ <Link href="/return-atlas/credits" prefetch={false}>Data credits</Link></p>
    </main>
    <Footer />
  </>;
}
