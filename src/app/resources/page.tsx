import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import ToolEmblem, { emblemForHref } from "@/components/ToolEmblem";
import { BASE_URL } from "@/lib/config";
import { pageMetadata } from "@/lib/page-metadata";
import { RESOURCES } from "@/lib/resources";
import styles from "./resources.module.css";

export const dynamic = "force-static";
const title = "Betting Guides: Fair Odds, Value, Kelly and CLV | Il Margine";
const description = "Short betting guides in plain English with real numbers: fair odds, value, closing line value, Kelly staking, checking a tipster and tennis retirement rules.";
export const metadata = pageMetadata({ path: "/resources", title, description });

export default function ResourcesPage() {
  const schema = { "@context": "https://schema.org", "@type": "CollectionPage", name: "Betting guides", description, url: `${BASE_URL}/resources`, mainEntity: { "@type": "ItemList", itemListElement: RESOURCES.map((guide, i) => ({ "@type": "ListItem", position: i + 1, name: guide.title, url: `${BASE_URL}${guide.href}` })) } };
  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <main className="site-container">
      <PageHeading title="Betting guides" icon="guide"><p>Pick your question. Each guide takes a few minutes, uses one example with real numbers and ends with a tool to try it on.</p></PageHeading>
      <ul className={styles.list}>{RESOURCES.map(guide => <li key={guide.href}><Link href={guide.href} prefetch={false}>
        <ToolEmblem name={emblemForHref(guide.href)} className={styles.art} />
        <div><h2>{guide.question}</h2><p>{guide.description}</p><span className={styles.time}>{guide.minRead} min read</span></div>
      </Link></li>)}</ul>
      <RelatedLinks title="More help" links={[
        { href: "/calculator", title: "Betting calculators", description: "Try the ideas on your own odds." },
        { href: "/faq", title: "Betting questions, answered", description: "Bet types, rules and odds in short answers." },
        { href: "/the-edge", title: "How we work", description: "Where our numbers come from, tool by tool." },
        { href: "/track-record", title: "Track record", description: "Every settled tip and the ROI by month." },
      ]} />
    </main><Footer />
  </div>;
}
