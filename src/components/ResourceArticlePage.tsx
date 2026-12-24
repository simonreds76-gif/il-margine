import type { ReactNode } from "react";
import Footer from "./Footer";
import PageHeading from "./PageHeading";
import RelatedLinks from "./RelatedLinks";
import ResourceContentsNav from "./ResourceContentsNav";
import type { EditorialIconName } from "./EditorialIcon";
import { emblemForHref } from "./ToolEmblem";
import { BASE_URL } from "@/lib/config";
import { RESOURCES } from "@/lib/resources";
import "./resource-guides.css";

type Props = { title: string; description: string; canonicalPath: string; datePublished?: string; dateModified?: string; toc: { id: string; label: string }[]; children: ReactNode; icon?: EditorialIconName; takeaway?: string };
export default function ResourceArticlePage({ title, description, canonicalPath, datePublished, dateModified, toc, children, takeaway }: Props) {
  const current = RESOURCES.find(r => r.href === canonicalPath);
  const at = RESOURCES.findIndex(r => r.href === canonicalPath), related = [1, 2].map(step => RESOURCES[(at + step) % RESOURCES.length]);
  const modified = dateModified ?? datePublished ?? "2026-09-23";
  const schemas = [{ "@context": "https://schema.org", "@type": "Article", headline: title, description, datePublished, dateModified: modified, author: { "@type": "Organization", name: "Il Margine" }, publisher: { "@type": "Organization", name: "Il Margine", logo: { "@type": "ImageObject", url: `${BASE_URL}/brand/20260913/logo.png` } }, image: `${BASE_URL}/brand/20260913/social.png`, mainEntityOfPage: `${BASE_URL}${canonicalPath}` }, { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: [{ "@type": "ListItem", position: 1, name: "Home", item: BASE_URL }, { "@type": "ListItem", position: 2, name: "Betting guides", item: `${BASE_URL}/resources` }, { "@type": "ListItem", position: 3, name: title, item: `${BASE_URL}${canonicalPath}` }] }];
  return <div className="guide-page">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schemas).replace(/</g, "\\u003c") }} />
    <div className="guide-container"><PageHeading title={title} icon={emblemForHref(canonicalPath)} parent={{href:"/resources",label:"Guides"}} meta={<><span>By Il Margine</span><time dateTime={modified}>Updated {new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${modified}T12:00:00Z`))}</time>{current && <span>{current.minRead} min read</span>}</>}><p>{description}</p></PageHeading></div>
    <main className="guide-container guide-layout"><ResourceContentsNav items={toc} /><article className="guide-copy">
      {takeaway && <aside className="guide-takeaway"><h2>In short</h2><p>{takeaway}</p></aside>}
      {children}
      <RelatedLinks title="Read or try next" links={[{ href: "/calculator", title: "Betting calculators", description: "Try it on your own odds.", icon: "tools" }, ...related.map(r => ({ href: r.href, title: r.question, description: r.title })), { href: "/resources", title: "All guides", description: "Seven short guides with real numbers." }]} />
    </article></main><Footer />
  </div>;
}
