import fs from "fs";
import path from "path";
import FaqBrowser from "@/components/FaqBrowser";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import legacyAnchors from "@/data/faq-legacy-anchors.json";
import { pageMetadata } from "@/lib/page-metadata";
import { parseFaqMd } from "@/lib/parse-faq";

const title = "Betting Questions Answered: Odds, Bet Types and Rules | Il Margine";
const description = "Plain answers to common betting questions: fair odds, 1X2, draw no bet, over 21.5 games, shots on target, own goals, retirements, units and staking.";
export const metadata = pageMetadata({ path: "/faq", title, description });

const spoken = (text: string) => text.replace(/\*\*([^*]+)\*\*/g, "$1").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/\n\n+/g, "\n").trim();

export default function FaqPage() {
  const sections = parseFaqMd(fs.readFileSync(path.join(process.cwd(), "docs", "faq-content.md"), "utf8"));
  const schema = { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: sections.flatMap(section => section.items.map(item => ({ "@type": "Question", name: item.q, acceptedAnswer: { "@type": "Answer", text: spoken(item.a) } }))) };
  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <main className="site-container">
      <PageHeading title="Betting questions, answered" icon="faq"><p>What the odds mean, how bets are settled, how to stake, and how our tips and pages work. Short answers, no jargon.</p></PageHeading>
      <FaqBrowser sections={sections} legacyAnchors={legacyAnchors} />
      <RelatedLinks title="Go a step further" links={[
        { href: "/calculator", title: "Betting calculators", description: "Fair odds, double chance, Kelly and more." },
        { href: "/resources", title: "Betting guides", description: "Longer explanations with real numbers." },
        { href: "/resources/tennis-retirement-rules", title: "Tennis retirement rules", description: "What 16 bookmakers do when a player retires." },
        { href: "/contact", title: "Ask us something", description: "If the answer is not here, send a message." },
      ]} />
    </main><Footer />
  </div>;
}
