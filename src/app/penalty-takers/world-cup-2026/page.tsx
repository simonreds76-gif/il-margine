import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import WorldCupBoard from "@/components/WorldCupBoard";
import WorldCupPenaltyList from "@/components/WorldCupPenaltyList";
import styles from "@/components/penalty-pages.module.css";
import { BASE_URL } from "@/lib/config";
import { inSentence, penaltiesOf, readWorldCupTeams, worldCupPenalties, worldCupResult, worldCupShootouts, worldCupTeamName, worldCupTotals, WORLD_CUP_ORDER_DATE, WORLD_CUP_PAGES_UPDATED, WORLD_CUP_PENALTIES_URL, WORLD_CUP_REGIONS } from "@/lib/world-cup-penalties";

const PAGE_TITLE = "World Cup 2026 Penalty Takers by Nation";
const PAGE_DESCRIPTION = "Penalty takers for all 48 teams at the 2026 World Cup, first and second choice, and every penalty taken at the tournament: who scored and who missed.";
const IMAGE = `${BASE_URL}/penalty-takers/world-cup-2026/opengraph-image`;

export const metadata: Metadata = {
  title: PAGE_TITLE,
  description: PAGE_DESCRIPTION,
  alternates: { canonical: WORLD_CUP_PENALTIES_URL },
  keywords: ["world cup 2026 penalty takers", "fifa world cup 2026 penalty takers", "who takes penalties in the world cup", "national team penalty takers", "world cup 2026 penalties scored and missed"],
  openGraph: { type: "website", url: WORLD_CUP_PENALTIES_URL, title: `${PAGE_TITLE} | Il Margine`, description: PAGE_DESCRIPTION, siteName: "Il Margine", images: [{ url: IMAGE, width: 1200, height: 630, alt: "Il Margine World Cup 2026 penalty takers" }] },
  twitter: { card: "summary_large_image", title: `${PAGE_TITLE} | Il Margine`, description: PAGE_DESCRIPTION, images: [IMAGE] },
  robots: { index: true, follow: true },
};

// The teams people look for most in Google.
const SEARCHED = ["Spain", "Argentina", "England", "Morocco", "Mexico", "Netherlands", "France", "Brazil", "Portugal"];

export default async function WorldCup2026PenaltyTakersPage() {
  const teams = await readWorldCupTeams(), totals = worldCupTotals();
  const rows = teams.map(({ slug, url, name, crest, region, group, first, second, key }) => {
    const mine = penaltiesOf(key);
    return { slug, url, name, crest, region, group, first, second, taken: mine.length, scored: mine.filter(row => row.outcome === "scored").length };
  });
  const json = [
    { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: [{ name: "Home", item: BASE_URL }, { name: "Penalty Takers", item: `${BASE_URL}/penalty-takers` }, { name: PAGE_TITLE, item: WORLD_CUP_PENALTIES_URL }].map((step, i) => ({ "@type": "ListItem", position: i + 1, ...step })) },
    { "@context": "https://schema.org", "@type": "CollectionPage", name: PAGE_TITLE, description: PAGE_DESCRIPTION, url: WORLD_CUP_PENALTIES_URL, dateModified: WORLD_CUP_PAGES_UPDATED, inLanguage: "en-GB", isPartOf: { "@type": "WebSite", name: "Il Margine", url: BASE_URL } },
    { "@context": "https://schema.org", "@type": "ItemList", name: "World Cup 2026 national team penalty taker pages", itemListElement: teams.map((team, i) => ({ "@type": "ListItem", position: i + 1, name: `${team.name} penalty taker`, url: `${BASE_URL}${team.url}` })) },
  ];
  return <div>
    {json.map((data, i) => <script key={i} type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(data) }} />)}
    <main id="main-content" className="site-container">
      <PageHeading title="World Cup 2026 penalty takers" crumb="World Cup 2026" icon="penalty" trail={[{ href: "/penalty-takers", label: "Penalty takers" }]} meta={<span>Order as it stood on {WORLD_CUP_ORDER_DATE}, before the tournament</span>}>
        <p>Who takes penalties for every team at the 2026 FIFA World Cup: the first-choice penalty taker, the second choice, and every penalty scored or missed at the tournament.</p></PageHeading>
      <WorldCupBoard rows={rows} regions={WORLD_CUP_REGIONS} />
      <section className={styles.section} aria-labelledby="every-penalty">
        <h2 id="every-penalty">Every penalty at the 2026 World Cup</h2>
        <p>All {totals.taken} penalties taken in the matches, in order. Shoot-outs are not counted.</p>
        <ul className={styles.facts}>
          <li><b>{totals.scored} of {totals.taken}</b>penalties scored</li>
          <li><b>{totals.first} of {totals.firstOnPitch}</b>taken by our first choice when he was on the pitch</li>
          <li><b>{totals.first + totals.second} of {totals.taken}</b>taken by our first or second choice</li>
        </ul>
        <WorldCupPenaltyList rows={worldCupPenalties} teams={teams} />
      </section>
      <section className={styles.section} aria-labelledby="searched">
        <h2 id="searched">Who takes penalties for each country?</h2>
        <p>The teams people ask about most. Every other country is in the table above.</p>
        <ul className={styles.rules}>{SEARCHED.map(key => teams.find(team => team.key === key)!).map(team => <li key={team.key}><h3><Link href={team.url} prefetch={false}>{team.name} penalty taker</Link></h3><p>{team.first}, then {team.second}. {worldCupResult(team)}</p></li>)}</ul>
      </section>
      <section className={styles.section} aria-labelledby="shoot-outs">
        <h2 id="shoot-outs">Shoot-outs</h2>
        <ul className={styles.log}>{worldCupShootouts.map(row => <li key={row.date}><span>{row.round}</span><span>{worldCupTeamName(row.winner)} beat {inSentence(worldCupTeamName(row.loser))} {row.score}</span></li>)}</ul>
      </section>
      <RelatedLinks title="Useful next" links={[
        { href: "/penalty-takers", title: "Club penalty takers", description: "All 96 clubs in the top five leagues, this season." },
        { href: "/penalty-news", title: "Penalty News", description: "A report on every league penalty." },
        { href: "/world-cup-2026-free-picks", title: "Our World Cup tips", description: "Every tip we posted, with the final record.", icon: "record" },
        { href: "/penalty-takers/methodology", title: "How we verify takers", description: "What changes an order, and what does not.", icon: "method" },
      ]} />
    </main><Footer /></div>;
}
