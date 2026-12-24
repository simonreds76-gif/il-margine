import Link from "next/link";
import CalculatorPage from "@/components/calculator/CalculatorPage";
import ClvLab from "@/components/calculator/ClvLab";
import { pageMetadata } from "@/lib/page-metadata";

export const dynamic = "force-static";
const title = "Closing Line Value (CLV) Calculator | Il Margine";
const description = "Free CLV calculator. Compare the odds you took with the closing odds, with the bookmaker’s margin removed, and see whether you beat the closing line and by how much.";
export const metadata = pageMetadata({ path: "/calculator/closing-line", title, description });

const faqs = [
  { question: "What is closing line value (CLV)?", answer: "It is how much better your odds were than the last odds before the start. Take 2.10 on something that closes at a fair 2.00 and your closing line value is +5%. It measures the price you got, not whether the bet won." },
  { question: "How do you calculate CLV?", answer: "Take the margin out of the closing odds to get the fair closing chance, then: your odds × fair closing chance − 1. With 2.10 taken and a fair close of 50%: 2.10 × 0.50 − 1 = +5%." },
  { question: "Why remove the margin from the closing odds?", answer: "Because the closing odds still have the bookmaker’s cut in them. Beating 1.95 looks like +7.7%, but if the fair close is 2.00 your real gain is +5%." },
  { question: "What is a good CLV?", answer: "Anything above zero on average, over a few hundred bets, against a sharp bookmaker. A few per cent is strong. One bet tells you very little." },
  { question: "Does beating the closing line mean I will win?", answer: "It is a good sign, not a promise. It counts for more when the closing odds come from a sharp market. Against a slow bookmaker it may only show that the bookmaker was late to move." },
  { question: "What if the line moved, not just the odds?", answer: "Then leave it blank. Over 2.5 and over 3.5 are different bets, so their odds cannot be compared. You need closing odds for the line you took." },
];

export default function ClosingLinePage() {
  return <CalculatorPage active="closing" heading="Closing line value (CLV) calculator" description={description}
    lede="Did you get a good price? Enter the odds you took and both closing odds. The margin comes out first, so you are measured against a fair closing price."
    how={{ title: "How to use it", steps: ["Enter the odds you took.", "Enter the closing odds for the same bet, from the last minutes before the start.", "Enter the closing odds for the other side, so the margin can be taken out.", "A plus means you beat the close."] }}
    meaning={{ title: "Why bettors track it", body: <><p>Results need hundreds of bets before they say much. The price you took says something after every bet.</p><p>Two warnings. The closing odds must come from a sharp market. And both prices must be for the same bet, with the same rules. More in the <Link href="/resources/closing-line-value">CLV guide</Link>.</p></> }}
    faqs={faqs}
    links={[
      { href: "/resources/closing-line-value", title: "CLV explained", description: "One bet, three prices, and when to leave it blank." },
      { href: "/calculator/no-vig", title: "Devig calculator", description: "Take the margin out of any market." },
    ]}><ClvLab /></CalculatorPage>;
}
