import Link from "next/link";
import Script from "next/script";
import BookmakerMark from "@/components/bookmakers/BookmakerMark";
import MarginTable from "@/components/bookmakers/MarginTable";
import { CalculatorFaq } from "@/components/calculator/CalculatorPage";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import marginsJson from "@/data/bookmaker-margins.json";
import { bestPrice, bookName, joinNames, lowestMargin, measuredOn, type BookmakerMargins } from "@/lib/bookmaker-margins";
import { pageMetadata } from "@/lib/page-metadata";
import styles from "./bookmakers.module.css";

export const dynamic = "force-static";
const margins = marginsJson as unknown as BookmakerMargins;
const all = margins.groups.all, leaders = lowestMargin(all), lowest = leaders[0], second = all.books[leaders.length], highest = all.books.at(-1)!, best = bestPrice(all), where = measuredOn(margins);
const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${value.slice(0, 10)}T12:00:00Z`));
const title = "Which UK Bookmaker Has the Lowest Margin? Football Odds Compared";
const description = `We measure the margin of ${all.books.length} UK bookmakers on home, draw and away odds in ${where}. See who takes the smallest cut and who has the best odds.`;
export const metadata = pageMetadata({ path: "/bookmakers", title, description });

/** William Hill counts page views with this script. It loads here only. */
const WILLIAM_HILL = "https://campaigns.williamhill.com/S.ashx?btag=a_214702b_1456c_&affid=1744894&siteid=214702&adid=1456&c=";
const partners = [["William Hill", "/api/go/william-hill"], ["Betway", "/api/go/betway"], ["Bwin", "/api/go/bwin"]];
const faqs = [
  { question: "Which UK bookmaker has the lowest margin on football?", answer: `${joinNames(leaders)}, with an average margin of ${lowest.margin.toFixed(1)}% on home, draw and away odds in ${all.matches} matches from ${where}. ${second ? `${bookName(second.book)} is next with ${second.margin.toFixed(1)}%. ` : ""}Measured up to ${day(margins.checkedAt)}.` },
  { question: "Which bookmaker has the best football odds?", answer: `No single one. ${joinNames(best)} had the highest odds most often, on ${best[0].best}% of home, draw and away prices, ties included. That still leaves ${100 - best[0].best}% where another bookmaker was better, so compare the exact bet before you place it.` },
  { question: "What is a bookmaker’s margin?", answer: "Turn the home, draw and away odds into percentages and add them up. Fair odds add up to 100%. If they add up to 105%, the margin is 5%. It is also called the overround, the vig or the juice." },
  { question: "What is a good margin on football match odds?", answer: `Lower is better. On the matches here UK bookmakers run from ${lowest.margin.toFixed(1)}% to ${highest.margin.toFixed(1)}%, so anything near the bottom of that range is good. Smaller leagues and player bets usually have higher margins.` },
  { question: "Is a low margin the same as good odds?", answer: "Not always. The margin covers all three results. A bookmaker with a low margin can still be short on the team you want. Use the margin to decide where to look first." },
  { question: "Are betting exchanges included?", answer: "No. An exchange takes commission on winnings and has no fixed margin, so the two cannot go in one table. Betfair here means Betfair Sportsbook." },
  { question: "Do partner links change the order?", answer: "No. The order comes only from the measured odds. Partner links are in their own box and may earn us a commission." },
];

export default function BookmakersPage() {
  return <div><Script src={WILLIAM_HILL} strategy="lazyOnload" /><main className="site-container">
    <PageHeading title="Lowest bookmaker margins" icon="margin" parent={{ href: "/tools", label: "Betting tools" }} meta={<><span>{all.matches} matches in {where}, {day(margins.first)} to {day(margins.last)}</span><span>Updated {day(margins.checkedAt)}</span></>}><p>Every bookmaker builds a cut into its odds. We measure it for {all.books.length} UK bookmakers on the same matches. The lowest is {joinNames(leaders)} at {lowest.margin.toFixed(1)}%, the highest is {bookName(highest.book)} at {highest.margin.toFixed(1)}%.</p></PageHeading>
    <MarginTable data={margins} />
    <div className={styles.two}>
      <section><h2>Why it matters</h2><p>Same match, same pick, £20 stake:</p><div className={styles.slips}><div><span>Win at 2.00</span><b>£40.00</b></div><div><span>Win at 2.10</span><b>£42.00</b></div></div><p>£2 more for one minute of looking. Over a season of bets that can be the difference between a small loss and a small profit.</p><p>Our <Link href="/football-atlas/fixtures">Football Matchday</Link> page shows who has the best odds on each match.</p></section>
      <section><h2>How we measure it</h2><ul><li>Full-time home, draw and away odds in the Premier League, La Liga, Serie A, Bundesliga and Ligue 1. A league joins once it has odds to compare.</li><li>Each match counts once, at our last reading in the 24 hours before kick-off. Earlier odds carry a bigger margin, so we leave them out.</li><li>Matches from the last 45 days.{all.matches < 50 ? ` ${all.matches} so far, so places close together can still change.` : ""}</li><li>Bookmakers are compared on the same matches. One that priced fewer than 6 in 10 of them is left out.</li><li>BetVictor is not in the table for now. The odds we receive for it do not look right, so we will not judge it on them.</li><li>Boosts, free bets and account limits are not counted.</li></ul></section>
    </div>
    <CalculatorFaq faqs={faqs} />
    <aside className={styles.partners} aria-label="Partner links"><div><h2>Partner bookmakers</h2><p>These links may earn us a commission. They do not change the order above. 18+. Check the terms on the bookmaker’s site.</p></div><nav aria-label="Partner bookmakers">{partners.map(([name, href]) => <a key={name} href={href} rel="sponsored nofollow"><BookmakerMark name={name} />{name}</a>)}</nav></aside>
    <RelatedLinks title="Useful next" links={[
      { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds and chances for every coming match." },
      { href: "/calculator/football", title: "1X2 odds calculator", description: "Fair odds for double chance and draw no bet." },
      { href: "/calculator/no-vig", title: "Devig calculator", description: "Take the margin out of any odds." },
      { href: "/resources/tennis-retirement-rules", title: "Tennis retirement rules", description: "What 16 bookmakers do when a player retires." },
      { href: "/resources/odds-value-stakes", title: "Four checks before a bet", description: "Odds, margin, value and stake in one example." },
    ]} />
  </main><Footer /></div>;
}
