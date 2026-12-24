import type { ReactNode } from "react";
import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks, { type RelatedLink } from "@/components/RelatedLinks";
import ToolEmblem from "@/components/ToolEmblem";
import { CALCULATORS, type CalculatorKey } from "@/lib/calculators";
import { BASE_URL } from "@/lib/config";
import styles from "./CalculatorPage.module.css";

export type Faq = { question: string; answer: string };
const json = (value: unknown) => ({ __html: JSON.stringify(value).replace(/</g, "\\u003c") });

export function CalculatorFaq({ faqs }: { faqs: readonly Faq[] }) {
  return <section className={styles.faq} aria-labelledby="calculator-faq">
    <script type="application/ld+json" dangerouslySetInnerHTML={json({ "@context": "https://schema.org", "@type": "FAQPage", mainEntity: faqs.map(({ question, answer }) => ({ "@type": "Question", name: question, acceptedAnswer: { "@type": "Answer", text: answer } })) })} />
    <h2 id="calculator-faq">Questions</h2>
    {faqs.map(({ question, answer }) => <details key={question}><summary>{question}</summary><p>{answer}</p></details>)}
  </section>;
}
export function SaferGambling() {
  return <p className={styles.small}>Calculators show arithmetic, not results. Only bet money you can afford to lose. 18+ Free help: <a href="https://www.gamcare.org.uk/" rel="noopener noreferrer">GamCare</a>, 0808 8020 133.</p>;
}

/** One calculator per page: the same strip above each, the tool first, then how to use it. */
export default function CalculatorPage({ active, heading, lede, children, how, meaning, faqs, links, description }: {
  active: CalculatorKey; heading: string; lede: string; description: string; children: ReactNode;
  how: { title: string; steps: ReactNode[] }; meaning: { title: string; body: ReactNode }; faqs: readonly Faq[]; links: RelatedLink[];
}) {
  const tool = CALCULATORS.find(item => item.key === active)!, url = `${BASE_URL}${tool.href}`;
  return <div className="calc-page"><main className="site-container">
    <script type="application/ld+json" dangerouslySetInnerHTML={json([
      { "@context": "https://schema.org", "@type": "WebApplication", name: heading, description, url, applicationCategory: "SportsApplication", operatingSystem: "Web", isAccessibleForFree: true, offers: { "@type": "Offer", price: 0, priceCurrency: "GBP" } },
      { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: [["Home", BASE_URL], ["Betting calculators", `${BASE_URL}/calculator`], [heading, url]].map(([name, item], i) => ({ "@type": "ListItem", position: i + 1, name, item })) },
    ])} />
    <PageHeading title={heading} icon={tool.icon} parent={{ href: "/calculator", label: "Calculators" }}><p>{lede}</p></PageHeading>
    <nav className={styles.strip} aria-label="Betting calculators">{CALCULATORS.map(item => <Link key={item.key} href={item.href} prefetch={false} aria-current={item.key === active ? "page" : undefined}><ToolEmblem name={item.icon} className={styles.mark} />{item.short}</Link>)}</nav>
    {children}
    <div className={styles.info}>
      <section><h2>{how.title}</h2><ol>{how.steps.map((step, i) => <li key={i}>{step}</li>)}</ol></section>
      <section><h2>{meaning.title}</h2>{meaning.body}</section>
    </div>
    <CalculatorFaq faqs={faqs} />
    <RelatedLinks title="Useful next" links={links} />
    <SaferGambling />
  </main><Footer /></div>;
}
