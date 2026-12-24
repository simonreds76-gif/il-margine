import Link from "next/link";
import CalculatorPage from "@/components/calculator/CalculatorPage";
import MarginLab from "@/components/calculator/MarginLab";
import { pageMetadata } from "@/lib/page-metadata";

export const dynamic = "force-static";
const title = "No-Vig Calculator: Devig Odds and Find Fair Odds | Il Margine";
const description = "Free devig calculator. Enter two or three decimal odds to remove the bookmaker’s margin and see fair odds and real chances. Proportional, Shin and odds ratio methods.";
export const metadata = pageMetadata({ path: "/calculator/no-vig", title, description });

const faqs = [
  { question: "What does devig mean?", answer: "To devig odds is to take out the vig, which is the bookmaker’s margin. What is left are fair odds: the price each outcome would have if the bookmaker took no cut. It is also called no-vig odds." },
  { question: "How do you calculate no-vig odds?", answer: "Turn each price into a chance with 1 ÷ odds, add the chances up, then divide each one by the total. Two prices of 1.90 are 52.63% each, 105.26% in all. Divide and you get 50% each, so the fair odds are 2.00. That is the proportional method." },
  { question: "Which devig method should I use?", answer: "For two close prices it hardly matters: all three agree. For a big favourite, Shin and odds ratio put more of the margin on the outsider, which is closer to how bookmakers price. Use one method all the time so your figures can be compared." },
  { question: "Can I devig a goalscorer market?", answer: "Not this way. Several players can score in the same match, so the chances do not have to add up to 100%. You need both sides of one bet, such as Yes and No on the same player." },
  { question: "What is the difference between overround and margin?", answer: "Overround is how far the chances go above 100%: two prices of 1.90 make 5.26%. The hold is the share of all stakes the bookmaker would keep if bets were balanced: 5.00% for the same prices." },
  { question: "Are fair odds the true chance?", answer: "They are the market’s best guess, not a fact. Odds from a sharp bookmaker close to the start are the best ones to use." },
];

export default function DevigPage() {
  return <CalculatorPage active="devig" heading="Devig calculator: fair odds with no margin" description={description}
    lede="Every bookmaker price has a margin inside it. Enter all the odds for one market and this takes the margin out, so you can see the fair odds and the real chances."
    how={{ title: "How to use it", steps: ["Enter the odds for every outcome in the market, from one bookmaker at one time.", "Read the overround. It is how much margin the bookmaker has added.", "Compare the fair odds with the best price you can find elsewhere."] }}
    meaning={{ title: "What is a good margin?", body: <><p>On top-league match odds, UK bookmakers usually sit at about 4% to 8%. Player bets are often far higher.</p><p>The lower the margin, the closer the odds are to fair. See <Link href="/bookmakers">which UK bookmakers take the smallest margin</Link>.</p></> }}
    faqs={faqs}
    links={[
      { href: "/bookmakers", title: "Bookmaker margins compared", description: "Which UK bookmakers take the smallest cut." },
      { href: "/resources/fair-odds-lab-explained", title: "What fair odds mean", description: "The idea in one coin toss." },
    ]}><MarginLab /></CalculatorPage>;
}
