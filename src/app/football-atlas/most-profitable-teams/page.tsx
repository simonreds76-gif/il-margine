import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import SeasonReturnsTable, { type SeasonClub } from "@/components/football-atlas/SeasonReturnsTable";
import own from "@/components/football-atlas/season-returns.module.css";
import styles from "@/components/penalty-pages.module.css";
import { clubRecords, leagueNames, nextSeason, signed } from "@/lib/club-records";
import { BASE_URL } from "@/lib/config";
import { researchClubSlug } from "@/lib/football-research-links";
import { pageMetadata } from "@/lib/page-metadata";
import { newsDate } from "@/lib/penalty-news";
import { seasonReturns } from "@/lib/season-returns.mjs";

export const dynamic = "force-static";
export const revalidate = false;

const { season, clubs } = seasonReturns(clubRecords), path = "/football-atlas/most-profitable-teams", url = `${BASE_URL}${path}`;
const best = clubs[0], worst = clubs.at(-1)!, through = clubs.reduce((day, club) => (club.last ?? "") > day ? club.last! : day, "");
const leagues = Object.entries(leagueNames).map(([key, label]) => ({ key, label, logo: `/league-logos/${key === "premier-league" ? "epl" : key}.png`, clubs: clubs.filter(club => club.league === key) }));
const premier = leagues[0].clubs[0];

export const metadata = pageMetadata({
  path, title: `Most Profitable Teams to Bet On ${season} | Il Margine`,
  description: `What the same bet on every league match returned this season, for all ${clubs.length} clubs in the Premier League, La Liga, Serie A, Bundesliga and Ligue 1.`,
});

const count = ["one", "two", "three", "four", "five"][nextSeason.best - 1];
const units = (value: number) => `${signed(value, 2)}u`;
const top = (part: "home" | "away"): SeasonClub[] => clubs.toSorted((a, b) => b[part].profit - a[part].profit).slice(0, 5);
const inTheBlack = clubs.filter(club => club.now.profit > 0).length;
const faq = [
  { question: `Which is the most profitable team to bet on in ${season}?`,
    answer: `${best.name}. Betting 1u on them to win every league match returned ${units(best.now.profit)}: ${best.now.wins} wins from ${best.now.bets} bets, an ROI of ${signed(best.now.roi)}%. With £10 a match that is ${best.now.profit < 0 ? "a loss" : "a profit"} of £${Math.abs(best.now.profit * 10).toFixed(2)}.` },
  { question: "Which is the most profitable Premier League team to bet on?",
    answer: `${premier.name}, with ${units(premier.now.profit)} from ${premier.now.bets} matches in ${season}. Over every Premier League match we hold since ${premier.first?.slice(0, 4)}, the same bet on them returned ${signed(premier.roi)}%.` },
  { question: "Which team loses bettors the most money?",
    answer: `${worst.name}: ${units(worst.now.profit)} from ${worst.now.bets} matches this season, with ${worst.now.wins || "no"} ${worst.now.wins === 1 ? "win" : "wins"}.` },
  { question: "Should I keep backing the teams at the top?",
    answer: `Not for that reason. One season is too few bets to tell a good price from variance: a single win at 9.00 adds 8u. Since ${nextSeason.from}, the ${count} most profitable clubs in each league returned ${signed(nextSeason.before)}% that season and ${signed(nextSeason.roi)}% in the next one.` },
  { question: "How is the profit worked out?",
    answer: "1u on the club to win every league match, home and away, at the last odds recorded before kick-off. A win at 2.50 makes 1.50u. A draw or a defeat costs 1u. Cups and European matches are not included." },
];

export default function MostProfitableTeamsPage() {
  const data = [
    { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: [["Home", BASE_URL], ["Club returns", `${BASE_URL}/football-atlas`], ["Most profitable teams", url]].map(([name, item], i) => ({ "@type": "ListItem", position: i + 1, name, item })) },
    { "@context": "https://schema.org", "@type": "CollectionPage", name: `Most profitable teams to bet on ${season}`, url, inLanguage: "en-GB", dateModified: through,
      mainEntity: { "@type": "ItemList", numberOfItems: clubs.length, itemListElement: clubs.map((club, i) => {
        const slug = researchClubSlug(club.league, club.name);
        return { "@type": "ListItem", position: i + 1, name: `${club.name}: ${units(club.now.profit)} from ${club.now.bets} bets`, ...(slug && { url: `${BASE_URL}/football-atlas/clubs/${slug}` }) };
      }) } },
    { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: faq.map(item => ({ "@type": "Question", name: item.question, acceptedAnswer: { "@type": "Answer", text: item.answer } })) },
  ];
  return <div>
    {data.map(item => <script key={item["@type"]} type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(item) }} />)}
    <main className="site-container">
      <PageHeading title={`Most profitable teams to bet on ${season}`} crumb="Most profitable teams" trail={[{ href: "/football-atlas", label: "Club returns" }]} icon="football"
        meta={<><span>{clubs.length} clubs, five leagues</span><span>League matches to <time dateTime={through}>{newsDate(through)}</time></span></>}>
        <p>{best.name} lead the top five leagues: 1u on them to win every league match returned {units(best.now.profit)}, with {best.now.wins} wins from {best.now.bets}. {worst.name} are last on {units(worst.now.profit)}. {inTheBlack} of the {clubs.length} clubs are in profit.</p></PageHeading>
      <nav className={`${styles.leagues} ${styles.tabs}`} aria-label="Leagues">{leagues.map(league => <a key={league.key} href={`#${league.key}`}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={league.logo} alt="" width={26} height={26} />{league.label}</a>)}</nav>

      <section className={styles.section} aria-labelledby="top-ten">
        <h2 id="top-ten">The ten most profitable teams</h2>
        <SeasonReturnsTable label={`Ten most profitable teams ${season}`} clubs={clubs.slice(0, 10)} from={nextSeason.from} league />
        <p className={own.after}>1u to win on every league match, at the last odds recorded before kick-off. The last column is the same bet on every top-division match since {nextSeason.from}.</p>
      </section>

      <section className={styles.section} aria-labelledby="stay">
        <h2 id="stay">Do they stay profitable?</h2>
        <p>Usually not. We took the {count} most profitable clubs in each league in every season since {nextSeason.from}, and made the same bets a season later.</p>
        <dl className={own.later}>
          <div><dt>ROI in the season they led</dt><dd data-tone="up">{signed(nextSeason.before)}%</dd></div>
          <div><dt>ROI in the next season, over {nextSeason.bets.toLocaleString("en-GB")} bets</dt><dd data-tone={nextSeason.roi >= 0 ? "up" : "down"}>{signed(nextSeason.roi)}%</dd></div>
          <div><dt>Clubs still in profit a season later</dt><dd>{nextSeason.inProfit} of {nextSeason.clubs}</dd></div>
        </dl>
        <p className={own.after}>Finished seasons only. Clubs that went down are not counted in the next season.</p>
      </section>

      {leagues.map(league => <section key={league.key} id={league.key} className={styles.section} aria-labelledby={`${league.key}-title`}>
        <h2 id={`${league.key}-title`} className={own.leagueHead}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={league.logo} alt="" width={38} height={38} loading="lazy" />Most profitable {league.label} teams</h2>
        <SeasonReturnsTable label={`${league.label} clubs by profit ${season}`} clubs={league.clubs} from={nextSeason.from} />
      </section>)}

      <section className={styles.section} aria-labelledby="venue">
        <h2 id="venue">Best at home and best away</h2>
        <div className={own.pair}>{(["home", "away"] as const).map(part => <div key={part}><h3>{part === "home" ? "At home" : "Away"}</h3><SeasonReturnsTable label={`Most profitable ${part === "home" ? "at home" : "away"} ${season}`} clubs={top(part)} part={part} league /></div>)}</div>
      </section>

      <section className={styles.section} aria-labelledby="questions">
        <h2 id="questions">Questions about betting on teams</h2>
        <div className={styles.qa}>{faq.map(item => <div key={item.question}><h3>{item.question}</h3><p>{item.answer}</p></div>)}</div>
        <p className={styles.foot}>Past results, not a forecast. 18+</p>
      </section>
      <RelatedLinks title="Useful next" links={[
        { href: "/football-atlas", title: "Club returns", description: `Every club since ${nextSeason.from}, by odds, venue, favourite or underdog.` },
        { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." },
        { href: "/manager-atlas", title: "Manager returns", description: "What backing each manager would have paid." },
        { href: "/return-atlas/players", title: "Tennis players", description: "The most profitable ATP players to bet on." },
      ]} />
    </main>
    <Footer />
  </div>;
}
