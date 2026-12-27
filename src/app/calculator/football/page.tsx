import CalculatorPage from "@/components/calculator/CalculatorPage";
import FootballPrices from "@/components/calculator/FootballPrices";
import { pageMetadata } from "@/lib/page-metadata";
import "./football-prices.css";

export const dynamic = "force-static";
// This title already brings Google visits. Do not change it with the page.
const title = "Double Chance & Draw No Bet Fair Odds Calculator | Il Margine";
const description = "Free 1X2 odds calculator. Enter home, draw and away odds to get fair odds for double chance and draw no bet, each win chance, and whether a bookmaker’s price is good.";
export const metadata = pageMetadata({ path: "/calculator/football", title, description });

const faqs = [
  { question: "What does 1X2 mean in betting?", answer: "It is the full-time result. 1 is a home win, X is a draw and 2 is an away win. It covers 90 minutes plus stoppage time, not extra time or penalties." },
  { question: "How do you work out double chance odds from 1X2?", answer: "Take the margin out of the three prices to get each chance, then add the two outcomes you want. If a home win is 50% and a draw is 30%, home or draw is 80%, so fair double chance odds are 1 ÷ 0.80 = 1.25." },
  { question: "How do you work out draw no bet odds?", answer: "The draw gives your stake back, so only the two wins count. Fair odds are the home chance plus the away chance, divided by the chance of the side you back. With 50% home and 20% away: (0.50 + 0.20) ÷ 0.50 = 1.40." },
  { question: "What do 1X, X2 and 12 mean?", answer: "They are the three double chance bets. 1X wins if the home team wins or draws. X2 wins if the away team wins or draws. 12 wins if either team wins, and loses on a draw." },
  { question: "Is draw no bet the same as a 0 handicap?", answer: "Yes, when both are for 90 minutes. A 0 handicap (level ball) refunds the draw in the same way. Double chance on a team pays out like a +0.5 handicap. The odds can still differ, so compare both." },
  { question: "How do you turn football odds into a win probability?", answer: "Divide 1 by each of the three odds, then divide each answer by their total. Odds of 1.95, 3.50 and 4.20 give 51.3%, 28.6% and 23.8%, which add up to 103.7%. Take out the extra and the home team wins 49.5% of the time, with a draw 27.6% and an away win 23.0%." },
  { question: "How do you work out fair draw odds?", answer: "Take the margin out of the three 1X2 odds to get the chance of a draw, then divide 1 by it. With odds of 1.95, 3.50 and 4.20 the draw chance is 27.6%, so the fair draw odds are 3.63. The bookmaker’s 3.50 is below that." },
  { question: "Can you make your own double chance or draw no bet?", answer: "Yes, by splitting your stake over the 1X2 odds. For home or draw, bet on both so they return the same. For home, draw no bet, put enough on the draw to get your whole stake back and the rest on home. With odds of 1.95 and 3.50, a £10 split is £7.14 on home and £2.86 on the draw, which pays like odds of 1.39. If the bookmaker offers more than that, take its bet instead." },
  { question: "Why are the bookmaker’s odds lower than the fair odds?", answer: "Because the bookmaker adds a margin to every market. Fair odds have none. If you find odds above the fair figure, the price may be good, as long as the 1X2 odds you started from are sound." },
];

export default function FootballCalculatorPage() {
  return <CalculatorPage active="football" heading="1X2, double chance and draw no bet calculator" description={description}
    lede="Enter the home, draw and away odds. You get each result’s chance and the fair odds for double chance and draw no bet, so you can see if a bookmaker is offering a good price. It takes decimal, fractional and American odds."
    how={{ title: "How to use the football odds calculator", steps: ["Enter the three 1X2 odds from one bookmaker, taken at the same time.", "Read the chances. The bookmaker’s margin has already been taken out.", "Pick the bet you want and enter the odds you can get. You see if they beat the fair odds, and if splitting your stake over the 1X2 odds pays more."] }}
    meaning={{ title: "Double chance or draw no bet?", body: <><p><strong>Double chance:</strong> the draw wins. You get smaller odds, and a draw pays you.</p><p><strong>Draw no bet:</strong> the draw is a refund. You get bigger odds, and a draw gives you your stake back.</p><p>Both cover 90 minutes plus stoppage time.</p></> }}
    faqs={faqs}
    links={[
      { href: "/calculator/asian-handicap", title: "Asian handicap calculator", description: "Payouts and fair odds for every line." },
      { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds and chances for every coming match." },
      { href: "/bookmakers", title: "Bookmaker margins", description: "Which UK bookmakers take the smallest cut." },
      { href: "/football-atlas", title: "Club returns", description: "What backing each club has paid since 2012/13." },
    ]}><FootballPrices /></CalculatorPage>;
}
