import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import ToolEmblem, { emblemForHref } from "@/components/ToolEmblem";
import { BASE_URL } from "@/lib/config";
import { BETTING_TOOL_GROUPS } from "@/lib/betting-tools";
import { pageMetadata } from "@/lib/page-metadata";
import styles from "./tools.module.css";

export const dynamic = "force-static";
const title = "Free Betting Tools: Calculators, Football & Tennis Research | Il Margine";
const description = "Every free betting tool on Il Margine: calculators for fair odds and staking, football and tennis research, penalty takers and UK bookmaker margins.";
export const metadata = pageMetadata({ path: "/tools", title, description });

export default function ToolsPage() {
  const schema = [
    { "@context": "https://schema.org", "@type": "CollectionPage", name: "Betting tools", description, url: `${BASE_URL}/tools`, mainEntity: { "@type": "ItemList", itemListElement: BETTING_TOOL_GROUPS.flatMap(group => group.tools).map((tool, i) => ({ "@type": "ListItem", position: i + 1, name: tool.title, url: `${BASE_URL}${tool.href}` })) } },
    { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: [{ "@type": "ListItem", position: 1, name: "Home", item: BASE_URL }, { "@type": "ListItem", position: 2, name: "Betting tools", item: `${BASE_URL}/tools` }] },
  ];
  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <main className="site-container">
      <PageHeading title="Betting tools" icon="tools" actions={<nav className={styles.jumps} aria-label="Jump to">{BETTING_TOOL_GROUPS.map(group => <a key={group.id} href={`#${group.id}`}>{group.title}</a>)}</nav>}><p>Everything here is free, with no account. Calculators for your own odds, and research on football, tennis and bookmakers.</p></PageHeading>
      <div id="tool-directory">{BETTING_TOOL_GROUPS.map(group => <section key={group.id} id={group.id} className={styles.group} aria-labelledby={`${group.id}-title`}>
        <h2 id={`${group.id}-title`}>{group.title}</h2><p>{group.description}</p>
        <ul className={styles.list}>{group.tools.map(tool => <li key={tool.href}><Link href={tool.href} prefetch={false}>
          <ToolEmblem name={emblemForHref(tool.href)} className={styles.art} />
          <span><strong>{tool.title}</strong><small>{tool.description}</small></span>
          <svg className={styles.arrow} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m9 5 7 7-7 7" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </Link></li>)}</ul>
      </section>)}</div>
      <RelatedLinks title="Before you use them" links={[
        { href: "/resources/odds-value-stakes", title: "Four checks before a bet", description: "Odds, margin, value and stake in one example." },
        { href: "/resources", title: "Betting guides", description: "Short explanations with real numbers." },
        { href: "/the-edge", title: "How we work", description: "Where our numbers come from, tool by tool." },
        { href: "/track-record", title: "Track record", description: "Every settled tip and the ROI by month." },
      ]} />
    </main><Footer />
  </div>;
}
