"use client";

import { useMemo, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { newsDate, newsLeagues, newsText, outcomeLabel, newsPagePath, NEWS_PAGE_SIZE, type PenaltyArticle } from "@/lib/penalty-news";
import styles from "./PenaltyNews.module.css";

/** The taker with his club crest. Without a photo the crest takes the whole square. */
export function NewsPhoto({ article: a, className = "" }: { article: PenaltyArticle; className?: string }) {
  const [failed, setFailed] = useState(false);
  const crestOnly = a.portrait === a.crest;
  return <span className={`${styles.photo} ${className}`} aria-hidden="true">
    <span data-crest={crestOnly || undefined}>{failed || !a.portrait ? <b>{a.player.split(" ").map(word => word[0]).slice(0, 2).join("")}</b>
      : <Image src={a.portrait} alt="" width={96} height={96} unoptimized onError={() => setFailed(true)} />}</span>
    {!crestOnly && a.crest && <Image src={a.crest} alt="" width={36} height={36} unoptimized />}
  </span>;
}

export function NewsOutcome({ outcome }: { outcome: string }) {
  const good = outcome === "scored";
  return <span className={styles.outcome} data-good={good || undefined}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{good ? <path d="m6 12.5 4 4L18 8" /> : <path d="m7 7 10 10m0-10L7 17" />}</svg>{outcome === "woodwork" ? "Hit the woodwork" : outcomeLabel[outcome]}</span>;
}

function PenaltyNewsCard({ article: a }: { article: PenaltyArticle }) {
  const text = newsText(a);
  return <li className={styles.card}>
    <NewsPhoto article={a} />
    <div>
      <p className={styles.meta}><span>{a.leagueLabel}</span><time dateTime={a.date}>{newsDate(a.date)}</time></p>
      <h3><Link href={`/penalty-news/${a.slug}`} prefetch={false}>{a.title}</Link></h3>
      <p className={styles.line}><NewsOutcome outcome={a.outcome} /><span>{a.home} <b>{a.homeScore}-{a.awayScore}</b> {a.away}</span></p>
    </div>
    <p>{text.find(line => /won the penalty|handball|VAR/.test(line)) ?? text[0]}</p>
  </li>;
}

export default function PenaltyNewsFeed({ articles, page = 1 }: { articles: PenaltyArticle[]; page?: number }) {
  const [league, setLeague] = useState("all"), [club, setClub] = useState("all"), [outcome, setOutcome] = useState("all");
  const [visible, setVisible] = useState(NEWS_PAGE_SIZE);
  const clubs = useMemo(() => [...new Set(articles.filter(a => league === "all" || a.league === league).map(a => a.club))].sort(), [articles, league]);
  const filtered = articles.filter(a => (league === "all" || a.league === league) && (club === "all" || a.club === club) && (outcome === "all" || (outcome === "scored" ? a.outcome === "scored" : a.outcome !== "scored")));
  const filtering = league !== "all" || club !== "all" || outcome !== "all";
  const pageCount = Math.ceil(articles.length / NEWS_PAGE_SIZE);
  const displayed = filtering ? filtered.slice(0, visible) : articles.slice((page - 1) * NEWS_PAGE_SIZE, page * NEWS_PAGE_SIZE);
  const pageNumbers = Array.from({ length: pageCount }, (_, i) => i + 1).filter(n => n === 1 || n === pageCount || Math.abs(n - page) <= 1);
  const pick = (set: (value: string) => void, value: string) => { set(value); setVisible(NEWS_PAGE_SIZE); };
  const reset = () => { setLeague("all"); setClub("all"); pick(setOutcome, "all"); };
  return <section aria-label="Penalty reports" id="reports">
    <div className={styles.filters}>
      <div className={styles.leagues} role="group" aria-label="League">{[{ key: "all", label: "All leagues" }, ...newsLeagues].map(item => <button type="button" key={item.key} aria-pressed={league === item.key} onClick={() => { setClub("all"); pick(setLeague, item.key); }}>
        {item.key !== "all" && <Image src={`/league-logos/${item.key}.png`} alt="" width={26} height={26} unoptimized />}{item.label}</button>)}</div>
      <label>Club<select value={club} onChange={event => pick(setClub, event.target.value)}><option value="all">All clubs</option>{clubs.map(name => <option key={name}>{name}</option>)}</select></label>
      <label>Result<select value={outcome} onChange={event => pick(setOutcome, event.target.value)}><option value="all">All</option><option value="scored">Scored</option><option value="not-scored">Not scored</option></select></label>
      {filtering && <button type="button" className={styles.reset} onClick={reset}>Clear</button>}
    </div>
    <div className={styles.head}><h2>{filtering ? "Matching penalties" : page === 1 ? "Latest penalties" : "Earlier penalties"}</h2>
      <p role="status">{filtered.length} {filtered.length === 1 ? "report" : "reports"}{!filtering && pageCount > 1 ? `, page ${page} of ${pageCount}` : ""}</p></div>
    {filtered.length ? <ul className={styles.grid}>{displayed.map(a => <PenaltyNewsCard key={a.id} article={a} />)}</ul>
      : <div className={styles.empty}><p>No penalty matches. Try another club or result.</p><button type="button" className={styles.reset} onClick={reset}>Show all penalties</button></div>}
    {filtering && filtered.length > visible && <button type="button" className={styles.more} onClick={() => setVisible(count => count + NEWS_PAGE_SIZE)}>Show more</button>}
    {!filtering && pageCount > 1 && <nav className={styles.pages} aria-label="Pages of penalty reports">
      {page > 1 && <Link href={`${newsPagePath(page - 1)}#reports`} prefetch={false} rel="prev">Newer</Link>}
      {pageNumbers.map((n, i) => <span key={n}>{i > 0 && n - pageNumbers[i - 1] > 1 && <span aria-hidden="true">…</span>}<Link href={`${newsPagePath(n)}#reports`} aria-label={`Page ${n}`} aria-current={n === page ? "page" : undefined} prefetch={false}>{n}</Link></span>)}
      {page < pageCount && <Link href={`${newsPagePath(page + 1)}#reports`} prefetch={false} rel="next">Older</Link>}
    </nav>}
  </section>;
}
