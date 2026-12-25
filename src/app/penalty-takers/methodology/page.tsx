import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import styles from "@/components/penalty-pages.module.css";
import { BASE_URL } from "@/lib/config";
import { CLUB_LEAGUES, CLUB_PENALTY_SEASON } from "@/lib/club-penalty-takers";

const PAGE_URL = `${BASE_URL}/penalty-takers/methodology`;
const PAGE_TITLE = "How Il Margine Verifies Club Penalty Takers";
const PAGE_DESCRIPTION = "The evidence, absence, shootout and correction rules behind Il Margine's club penalty-taker hierarchies.";

export const metadata: Metadata = {
  title: PAGE_TITLE,
  description: PAGE_DESCRIPTION,
  alternates: { canonical: PAGE_URL },
  openGraph: { type: "article", url: PAGE_URL, title: `${PAGE_TITLE} | Il Margine`, description: PAGE_DESCRIPTION, siteName: "Il Margine" },
  robots: { index: true, follow: true },
};

const RULES = [
  { title: "Match penalties count most", body: "A penalty in normal or extra time is the best evidence. We note who took it, what happened, and whether the first choice was on the pitch." },
  { title: "Absence is not a promotion", body: "If the second choice takes one while the first choice is injured, suspended or off the pitch, the order stays as it is." },
  { title: "Shootouts are supporting evidence", body: "A shootout shows who the manager trusts, but several players have to take one. On its own it cannot put a player above the man who takes them in matches." },
  { title: "One miss changes nothing", body: "A miss alone does not cost a player his place. A team-mate taking the next one while he is on the pitch can." },
  { title: "No guesses", body: "If we do not know who is next in line, we say so and leave the place empty." },
  { title: "A person decides", body: "New penalties are recorded automatically. The order only changes after someone has checked the match." },
];

export default function ClubPenaltyMethodologyPage() {
  const breadcrumbData = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Home", item: BASE_URL },
      { "@type": "ListItem", position: 2, name: "Penalty Takers", item: `${BASE_URL}/penalty-takers` },
      { "@type": "ListItem", position: 3, name: "Methodology", item: PAGE_URL },
    ],
  };
  const articleData = {
    "@context": "https://schema.org",
    "@type": "Article",
    headline: PAGE_TITLE,
    description: PAGE_DESCRIPTION,
    url: PAGE_URL,
    datePublished: "2026-07-10",
    dateModified: "2026-12-25",
    author: { "@type": "Organization", name: "Il Margine", url: BASE_URL },
    publisher: { "@type": "Organization", name: "Il Margine", url: BASE_URL },
  };

  return (
    <div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbData) }} />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(articleData) }} />
      <main className="site-container">
        <PageHeading title="How we verify club penalty takers" crumb="How we verify" icon="method" trail={[{ href: "/penalty-takers", label: "Penalty takers" }]}>
          <p>We record every league penalty of {CLUB_PENALTY_SEASON}: who took it, whether he scored, and whether the first choice was on the pitch. These are the rules that decide the order.</p></PageHeading>
        <ul className={styles.rules}>{RULES.map(rule => <li key={rule.title}><h2>{rule.title}</h2><p>{rule.body}</p></li>)}</ul>
        <section className={styles.section} aria-labelledby="dates">
          <h2 id="dates">Dates and mistakes</h2>
          <p>Each club page says how far our record of league penalties runs. If we have checked the order more recently, it shows that date too.</p>
          <p>Spotted a wrong name? <Link href="/contact" className={styles.link}>Tell us</Link> and we will check it.</p>
        </section>
        <section className={styles.section} aria-labelledby="leagues">
          <h2 id="leagues">See the orders</h2>
          <nav className={`${styles.leagues} ${styles.lower}`} aria-label="Leagues">{CLUB_LEAGUES.map(league => <Link key={league.key} href={`/penalty-takers/${league.key}`} prefetch={false}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={league.logoPath} alt="" width={26} height={26} />{league.label}</Link>)}</nav>
        </section>
        <RelatedLinks title="Useful next" links={[
          { href: "/penalty-takers", title: "Club penalty takers", description: "Every club in the top five leagues." },
          { href: "/the-edge", title: "How we work", description: "Where our numbers come from, tool by tool." },
        ]} />
      </main>
      <Footer />
    </div>
  );
}
