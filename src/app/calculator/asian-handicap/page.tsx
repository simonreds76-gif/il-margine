import CalculatorPage from "@/components/calculator/CalculatorPage";
import HandicapChart from "@/components/calculator/HandicapChart";
import HandicapLab from "@/components/calculator/HandicapLab";
import { pageMetadata } from "@/lib/page-metadata";
import "../football/football-prices.css";
import "./handicap.css";

export const dynamic = "force-static";
const title = "Asian Handicap Calculator: Payouts & Fair Odds | Il Margine";
const description = "Free Asian handicap calculator. See what any line pays for every result, quarter lines included, and turn 1X2 odds into fair odds for every handicap.";
export const metadata = pageMetadata({ path: "/calculator/asian-handicap", title, description });

const faqs = [
  { question: "What is an Asian handicap?", answer: "One team starts with goals added or taken away, so there are only two sides to bet on. Your bet is settled on the score after the handicap. Back a team at −1 and it has to win by two or more. If it wins by exactly one, you get your stake back." },
  { question: "What does a −0.25 handicap mean?", answer: "Half your stake is on 0 and half on −0.5. If your team wins, the whole bet wins. If it draws, you get half your stake back and lose the other half. If it loses, you lose it all. Some bookmakers write it as 0, −0.5." },
  { question: "What does a −0.75 handicap mean?", answer: "Half your stake is on −0.5 and half on −1. If your team wins by two or more, the whole bet wins. If it wins by one, half wins and the other half is given back. A draw or a defeat loses. £10 at 1.95 returns £14.75 when the team wins by one." },
  { question: "What does a +0.25 handicap mean?", answer: "Half your stake is on 0 and half on +0.5. If your team wins, the whole bet wins. If it draws, half wins and the other half is given back. If it loses, you lose it all." },
  { question: "What does a +1.5 handicap mean?", answer: "Your team can lose by one goal and the bet still wins. It loses only if the team goes down by two or more. There is no refund on half lines such as +0.5, +1.5 and +2.5." },
  { question: "Is Asian handicap 0 the same as draw no bet?", answer: "Yes, for 90 minutes. Both give your stake back on a draw. In the same way, −0.5 is the normal match bet and +0.5 is double chance. The odds can still differ, so compare them." },
  { question: "How do you turn 1X2 odds into Asian handicap odds?", answer: "Take the bookmaker’s margin out of the three match odds to get the chance of each result. Then find the chance of every score that fits them. Add up the scores that win, half win, half lose and lose on your line. This calculator does all of it. With 1.70, 3.80 and 5.00, the fair odds for the home team at −0.75 are 2.01." },
  { question: "How accurate are the fair odds?", answer: "We checked the method on 12,456 matches in the five big European leagues since 2019, using the last odds before kick-off. It gave the home team a 23.7% chance at −1.5 and that bet won 22.3% of the time. At +1.5 it gave 85.1% and the bet won 85.3%. Big minus lines are the hardest, so ask for a bit more there." },
  { question: "Does extra time count in an Asian handicap?", answer: "Normally not. Bets are settled on 90 minutes plus stoppage time, unless the bookmaker says otherwise for that match." },
];

export default function HandicapCalculatorPage() {
  return <CalculatorPage active="handicap" heading="Asian handicap calculator" description={description}
    lede="Pick a team, a line and your odds to see what each result pays, half wins and half losses included. Add the match odds and you also get the fair odds for every line."
    how={{ title: "How to use the Asian handicap calculator", steps: ["Pick the team and the handicap, then enter the odds you can get and your stake.", "Read what comes back for each result.", "Enter the home, draw and away odds from one bookmaker. You see if your handicap odds beat the fair odds."] }}
    meaning={{ title: "Whole, half and quarter lines", body: <><p><strong>Whole lines (0, 1, 2):</strong> you can get your stake back.</p><p><strong>Half lines (0.5, 1.5):</strong> the bet wins or loses, nothing in between.</p><p><strong>Quarter lines (0.25, 0.75):</strong> your stake is split over the two lines beside it, so you can win or lose half.</p></> }}
    faqs={faqs}
    links={[
      { href: "/calculator/football", title: "Double chance and draw no bet", description: "Fair odds for the bets closest to a handicap." },
      { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds and chances for every coming match." },
      { href: "/bookmakers", title: "Bookmaker margins", description: "Which UK bookmakers take the smallest cut." },
      { href: "/calculator/no-vig", title: "Devig calculator", description: "Fair odds for any market with two or three results." },
    ]}><HandicapLab /><HandicapChart /></CalculatorPage>;
}
