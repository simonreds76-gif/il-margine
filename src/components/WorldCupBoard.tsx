"use client";

import Link from "next/link";
import { useState } from "react";
import { foldNameText } from "@/lib/player-name-matching";
import styles from "./penalty-pages.module.css";

export type NationRow = { slug: string; url: string; name: string; crest: string; region: string; group: string; first: string; second: string; taken: number; scored: number };
const normalize = (value: string) => foldNameText(value).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

/** The 48 countries, one row each, with a search and a filter by part of the world. */
export default function WorldCupBoard({ rows, regions }: { rows: NationRow[]; regions: { key: string; label: string }[] }) {
  const [query, setQuery] = useState(""), [region, setRegion] = useState("all");
  const words = normalize(query).split(" ").filter(Boolean);
  const visible = rows.filter(row => region === "all" || row.region === region)
    .filter(row => words.every(word => normalize(`${row.name} ${row.slug} ${row.first} ${row.second} group ${row.group}`).split(" ").some(part => part.startsWith(word))));
  return <div className={styles.board}>
    <div className={styles.finder}>
      <label htmlFor="nation-search">Find a country or player</label>
      <div role="search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
        <input id="nation-search" type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="France, Messi, Group C…" autoComplete="off" autoCapitalize="off" spellCheck={false} aria-controls="nation-rows" /></div>
      <div className={`${styles.leagues} ${styles.regions}`} role="group" aria-label="Part of the world">
        {[{ key: "all", label: "All 48" }, ...regions].map(item => <button key={item.key} type="button" aria-pressed={region === item.key} onClick={() => setRegion(item.key)}>{item.label}</button>)}
      </div>
    </div>
    <p role="status" aria-live="polite" className={styles.count}>{visible.length} {visible.length === 1 ? "country" : "countries"}</p>
    {visible.length > 0 && <div className={`${styles.heads} ${styles.nations}`} aria-hidden="true"><span>Country</span><span>First choice</span><span>Second choice</span><span>At the World Cup</span></div>}
    <ul id="nation-rows" className={`${styles.rows} ${styles.nationRows}`}>{visible.map(row => <li key={row.slug}><Link href={row.url} prefetch={false}>
      <span className={styles.club}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={row.crest} alt="" width={34} height={34} loading="lazy" /><span><strong>{row.name}</strong><em>Group {row.group}</em></span></span>
      <span className={styles.taker}><span><small>First choice</small>{row.first}</span></span>
      <span className={styles.deputy}><span><small>Second choice</small>{row.second}</span></span>
      <span className={styles.season}>{row.taken ? <><b>{row.scored}/{row.taken}</b> scored</> : "No penalty"}</span>
    </Link></li>)}</ul>
    {!visible.length && <p className={styles.empty}>No country or player with that name. {region !== "all" && <button type="button" onClick={() => setRegion("all")}>Search all 48</button>}</p>}
  </div>;
}
