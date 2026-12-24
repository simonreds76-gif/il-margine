import Link from "next/link";
import CalculatorPage from "@/components/calculator/CalculatorPage";
import KellyLab from "@/components/calculator/KellyLab";
import { pageMetadata } from "@/lib/page-metadata";

export const dynamic = "force-static";
const title = "Kelly Criterion Calculator for Betting | Il Margine";
const description = "Free Kelly criterion calculator. Enter your bank, the decimal odds and your win chance to get a full, half, quarter or tenth Kelly stake, then test a wrong estimate.";
export const metadata = pageMetadata({ path: "/calculator/kelly", title, description });

const faqs = [
  { question: "What is the Kelly criterion formula?", answer: "Stake as a share of your bank = (odds × win chance − 1) ÷ (odds − 1). At odds of 2.10 with a 50% chance: (2.10 × 0.50 − 1) ÷ 1.10 = 4.5% of the bank. If the answer is zero or less, there is no bet." },
  { question: "What is quarter Kelly?", answer: "A quarter of the full Kelly stake. If full Kelly says £45, quarter Kelly is about £11. In theory it keeps around 44% of the growth with far smaller swings, which is why many bettors use a fraction." },
  { question: "Why not use full Kelly?", answer: "Because nobody knows the exact chance. If you think a bet is 55% and it is really 52%, full Kelly stakes two and a half times too much at odds of 2.00, and your bank shrinks over time even though the bet is good." },
  { question: "What Kelly fraction does Il Margine use?", answer: "A tenth of Kelly on football player props and a quarter on tennis. Our estimates for player props are less certain, so the fraction is smaller. That is our choice, not advice for your bank." },
  { question: "Can I use Kelly for several bets at once?", answer: "Not by adding up the single stakes. Two bets on the same match can lose together, so the total would be too high. Cut each stake and set a limit for how much is at risk at one time." },
  { question: "Does Kelly work for losing bets?", answer: "No. If the odds are too low for the real chance, the right stake is zero. No staking plan makes a bad price good." },
];

export default function KellyPage() {
  return <CalculatorPage active="kelly" heading="Kelly criterion calculator" description={description}
    lede="Enter your bank, the odds and your own win chance to get a stake. Then move the slider to see what happens to your bank if your win chance is too high."
    how={{ title: "How to use it", steps: ["Enter the bank you keep for betting, not your savings.", "Enter the odds you can really get and the win chance you believe in.", "Pick a fraction. Smaller fractions give smaller swings.", "Move the slider to test a wrong estimate before you trust the stake."] }}
    meaning={{ title: "What Kelly does", body: <><p>Kelly finds the stake that grows a bank fastest over a very long time, <strong>if your win chance is right</strong>. Bet less and you grow slower with smaller falls. Bet more and you grow slower with bigger falls.</p><p>So the hard part is the chance, not the formula. The <Link href="/resources/kelly-criterion-sports-betting">Kelly guide</Link> works through an example.</p></> }}
    faqs={faqs}
    links={[
      { href: "/resources/kelly-criterion-sports-betting", title: "Kelly explained", description: "A £1,000 example, step by step." },
      { href: "/calculator/returns", title: "Returns calculator", description: "See how bad the bad runs can get." },
    ]}><KellyLab /></CalculatorPage>;
}
