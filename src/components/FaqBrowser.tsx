"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import FaqAnswer from "./FaqAnswer";
import ToolEmblem, { type ToolEmblemName } from "./ToolEmblem";
import styles from "./FaqBrowser.module.css";
import { questionSlug, type FaqSection } from "@/lib/parse-faq";

const icons: Record<string, ToolEmblemName> = { "odds-and-value": "price", "bet-types-explained": "football-price", "how-bets-are-settled": "method", "staking-and-your-bank": "kelly", "our-tips-and-record": "record", "return-atlas": "returns", "safer-gambling": "safer" };
const plain = (value: string) => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** Every answer is in the page from the start. The search only hides the ones that do not match. */
export default function FaqBrowser({ sections, legacyAnchors }: { sections: FaqSection[]; legacyAnchors: Record<string, string[]> }) {
  const [query, setQuery] = useState("");
  const words = plain(query).trim().split(/\s+/).filter(Boolean);
  const matches = (item: { q: string; a: string }) => { const text = plain(`${item.q} ${item.a}`); return words.every(word => text.includes(word)); };
  const count = sections.reduce((sum, section) => sum + section.items.filter(matches).length, 0);

  useEffect(() => {
    let frame = 0;
    const openHash = () => {
      let id = "";
      try { id = decodeURIComponent(window.location.hash.slice(1)); } catch { return; }
      if (!id) return;
      setQuery("");
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const target = document.getElementById(id);
        if (target instanceof HTMLDetailsElement) target.open = true;
        target?.scrollIntoView({ block: "start" });
      });
    };
    openHash(); window.addEventListener("hashchange", openHash);
    return () => { cancelAnimationFrame(frame); window.removeEventListener("hashchange", openHash); };
  }, []);

  return <div className={styles.layout}>
    <div className={styles.side}>
      <label className={styles.search}><span className="sr-only">Search the questions</span>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="6.500" /><path d="m16 16 5 5" strokeLinecap="round" /></svg>
        <input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search, e.g. own goal" autoComplete="off" /></label>
      <nav className={styles.topics} aria-label="Topics">{sections.map(section => <a key={section.id} href={`#${section.id}`} onClick={() => setQuery("")}><ToolEmblem name={icons[section.id] ?? "faq"} className={styles.mark} />{section.title}</a>)}</nav>
    </div>
    <div>
      <p className={words.length ? styles.count : "sr-only"} role="status">{count} {count === 1 ? "answer" : "answers"}{words.length ? ` for “${query.trim()}”` : ""}</p>
      {count === 0 && <div className={styles.empty}><p>Nothing matches. Try one shorter word.</p><button type="button" onClick={() => setQuery("")}>Show every question</button><Link href="/contact">Ask us</Link></div>}
      {sections.map(section => <section key={section.id} id={section.id} className={styles.group} hidden={!section.items.some(matches)}>
        {(legacyAnchors[section.id] ?? []).map(id => <span key={id} id={id} className={styles.anchor} />)}
        <h2><ToolEmblem name={icons[section.id] ?? "faq"} className={styles.mark} />{section.title}</h2>
        {section.items.map(item => <details key={item.q} id={questionSlug(item.q)} hidden={!matches(item)} open={words.length > 0 || undefined}><summary><h3>{item.q}</h3></summary><div className={styles.answer}><FaqAnswer text={item.a} /></div></details>)}
      </section>)}
    </div>
  </div>;
}
