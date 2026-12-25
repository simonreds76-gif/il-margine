import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PriceWorkbench from "@/components/PriceWorkbench";
import RelatedLinks from "@/components/RelatedLinks";
import ToolEmblem, { emblemForHref } from "@/components/ToolEmblem";
import { pageMetadata } from "@/lib/page-metadata";
import styles from "./method.module.css";

export const dynamic = "force-static";
const title = "How We Work: Our Betting Method, Tool by Tool | Il Margine";
const description = "How Il Margine finds value: a win chance, fair odds, the best price and a public record. Plus what goes into each tool, and what each one cannot tell you.";
export const metadata = pageMetadata({ path: "/the-edge", title, description });

const steps = [
  ["Work out the chance", "From results, minutes, line-ups and how the opponent plays."],
  ["Turn it into fair odds", "1 ÷ the chance. A 40% chance is fair at 2.50."],
  ["Look for a better price", "We compare the same bet at several bookmakers. No better price, no tip."],
  ["Write it down", "Odds, bookmaker and stake go on the record when we post. So does the result."],
];
const tools = [
  { href: "/fair-odds-lab", name: "Fair Odds Lab", uses: "A goalscorer model with the expected line-up, then the confirmed one, and who takes the penalties. Our fair odds sit next to the best bookmaker odds.", limit: "The fair odds assume the player starts. It is research, not a list of tips." },
  { href: "/fair-odds-lab/aerial", name: "Air Control", uses: "How often a player heads at goal, how many headed shots his club takes and the opponent allows, his aerial duels and his height against the defenders.", limit: "Tested on 643 matches it had not seen, and closer than a player’s own average. There is no proof yet that it beats the bookmakers." },
  { href: "/penalty-takers", name: "Penalty takers", uses: "Who took each penalty, who else was on the pitch, and what managers and players have said. A person checks every change.", limit: "A manager can change his mind on the day. If we do not know who is next, we leave the place empty." },
  { href: "/football-atlas/fixtures", name: "Football Matchday", uses: "The odds of 11 UK bookmakers, read through the day. The chances are the market’s, with the margin taken out.", limit: "These are the market’s chances, not ours." },
  { href: "/return-atlas", name: "Return Atlas", uses: "One unit on every match at the odds recorded before it, for clubs, managers and tennis players. The variance range shows what the same bets would do if the odds were right.", limit: "It is history. Most records sit inside the variance range." },
  { href: "/bookmakers", name: "Bookmaker margins", uses: "The home, draw and away odds of UK bookmakers on the same matches, read in the 24 hours before kick-off.", limit: "It is a small sample. A low margin on match odds does not mean good odds on player bets." },
];

export default function MethodPage() {
  return <div><main className="site-container">
    <PageHeading title="How we work" icon="method"><p>We look for odds that are bigger than they should be. This page shows how, what goes into each tool and what each one cannot tell you.</p></PageHeading>
    <PriceWorkbench />
    <ol className={styles.steps}>{steps.map(([name, text]) => <li key={name}><strong>{name}</strong><p>{text}</p></li>)}</ol>
    <section className={styles.section} aria-labelledby="tools-title"><h2 id="tools-title">What goes into each tool</h2><p>The main tools and where their numbers come from.</p>
      <ul className={styles.tools}>{tools.map(tool => <li key={tool.href}><ToolEmblem name={emblemForHref(tool.href)} className={styles.art} /><h3><Link href={tool.href} prefetch={false}>{tool.name}</Link></h3><div><b>What it uses</b>{tool.uses}</div><div><b>What it cannot tell you</b>{tool.limit}</div></li>)}</ul></section>
    <section className={styles.section} aria-labelledby="rules-title"><h2 id="rules-title">Our own rules</h2>
      <div className={styles.rules}>
        <section><h3>Tips and research are kept apart</h3><p>A tip has odds, a bookmaker and a stake, and goes on the track record. A gap between our fair odds and a bookmaker’s odds is not a tip.</p></section>
        <section><h3>New models are tested first</h3><p>We test on matches the model has not seen, then follow it on paper, with no money, before we trust it.</p></section>
        <section><h3>The price decides</h3><p>We have no daily number of tips to reach. If the odds have gone by the time you look, the value may have gone too.</p></section>
        <section><h3>Mistakes get fixed in the open</h3><p>If something looks wrong, <Link href="/contact" style={{ color: "#8ce5bd", textDecoration: "underline", textUnderlineOffset: 3 }}>tell us</Link>. We check it against a source before we change a record.</p></section>
      </div></section>
    <RelatedLinks title="Check it yourself" links={[
      { href: "/track-record", title: "Track record", description: "Every settled tip and the ROI by month." },
      { href: "/resources/how-to-read-a-tipster-track-record", title: "How to check a tipster", description: "Use it on us too." },
      { href: "/calculator", title: "Betting calculators", description: "Do the sums with your own odds." },
      { href: "/faq", title: "Betting questions, answered", description: "Odds, bet types and rules in short answers." },
    ]} />
  </main><Footer /></div>;
}
