import Link from "next/link";
import CalculatorPage from "@/components/calculator/CalculatorPage";
import ReturnsPanel from "@/components/calculator/ReturnsPanel";
import { summarizeCalculatorRecord } from "@/lib/calculator/record";
import { pageMetadata } from "@/lib/page-metadata";
import { fetchRecordMarketStats } from "@/lib/public-record";

// Settlements invalidate this route. Avoid rendering simulations on every request.
export const revalidate = 86400;
const title = "Betting Returns Calculator: Bankroll and Drawdown | Il Margine";
const description = "Free betting returns simulator. Choose a stake and bank, run our settled record 400 times and see the usual finish, the unlucky one in twenty and the deepest fall.";
export const metadata = pageMetadata({ path: "/calculator/returns", title, description });

const faqs = [
  { question: "Is this what I would have won following the tips?", answer: "No. It takes our win rate and ROI and plays them out 400 times at one typical price. It does not replay the real bets in order, and you may not have got the same odds or stakes." },
  { question: "What is drawdown in betting?", answer: "The fall from your highest bank to the lowest point after it. A bank that goes from £3,000 to £2,100 has a £900 drawdown, even if it ends the season in profit." },
  { question: "Why does it show a range and not one line?", answer: "Because the same edge can give very different seasons. One straight line hides the losing runs, and the losing runs are what decide if your bank survives." },
  { question: "What does “how much of the edge you get” mean?", answer: "Odds move after a tip is posted. If you bet late or your account is limited, you get part of the edge. Lower the setting to see what that does. It is an example, not a measurement of your prices." },
  { question: "How big should my betting bank be?", answer: "Big enough that the worst one in twenty fall would not make you stop or chase. Set the stake first, look at the severe fall, then change the bank or the stake until you could live with it." },
];

export default async function ReturnsPage() {
  const record = summarizeCalculatorRecord(await fetchRecordMarketStats());
  return <CalculatorPage active="returns" heading="Betting returns and bankroll calculator" description={description}
    lede="Pick a stake and a bank. We take the win rate and ROI from our settled bets and play them out 400 times, so you see the good runs, the usual ones and the bad ones."
    how={{ title: "How to use it", steps: ["Pick a stake and the bank you would start with.", "Lower the edge setting if you usually bet late or get smaller odds.", "Look at the severe fall before the profit. That is the run you must be able to sit through."] }}
    meaning={{ title: "What it is not", body: <><p>It is not a forecast. It assumes each bet is separate, at one typical price, with the same edge as before. Real results are messier.</p><p>The bets behind it are on our <Link href="/track-record">track record</Link>, one by one.</p></> }}
    faqs={faqs}
    links={[
      { href: "/track-record", title: "Track record", description: "Every settled tip and the ROI by month." },
      { href: "/calculator/kelly", title: "Kelly calculator", description: "Size a stake from the odds and your win chance." },
    ]}><ReturnsPanel initialRecord={record} /></CalculatorPage>;
}
