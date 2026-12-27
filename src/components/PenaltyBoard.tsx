"use client";

import Link from "next/link";
import { useState } from "react";
import { foldNameText } from "@/lib/player-name-matching";
import type { BoardRow } from "@/lib/penalty-board";
import PenaltyTakerPortrait from "./PenaltyTakerPortrait";
import styles from "./penalty-pages.module.css";

const normalize = (value: string) => foldNameText(value).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const LABELS = ["First choice", "Second choice", "Third choice"];

/** Clubs and their takers, one row each. With leagues it can be filtered; with a short list first, the rest opens on request. */
export default function PenaltyBoard({ rows, leagues = [], first, example = "Arsenal, Palmer, Grimaldo…", labels = LABELS, total = "This season", nobody = "Not named yet" }: {
  rows: BoardRow[]; example?: string; leagues?: { key: string; label: string; logo: string }[]; first?: string[];
  /** Column names, for the corner and free-kick pages. */ labels?: string[]; total?: string; nobody?: string;
}) {
  const [query, setQuery] = useState(""), [league, setLeague] = useState("all"), [open, setOpen] = useState(!first);
  const words = normalize(query).split(" ").filter(Boolean);
  const matches = rows.filter(row => league === "all" || row.league === league)
    .filter(row => words.every(word => normalize(`${row.club} ${row.players.map(p => p.name).join(" ")} ${row.leagueLabel}`).includes(word)));
  const short = !open && !words.length && league === "all";
  const visible = short ? rows.filter(row => first?.includes(row.url)) : matches;

  return <div id="penalty-finder" className={styles.board}>
    <div className={styles.finder}>
      <label htmlFor="penalty-search">Find a club or player</label>
      <div role="search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
        <input id="penalty-search" type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder={example} autoComplete="off" autoCapitalize="off" spellCheck={false} aria-controls="penalty-rows" /></div>
      {leagues.length > 0 && <div className={styles.leagues} role="group" aria-label="League">
        {[{ key: "all", label: "All leagues", logo: "" }, ...leagues].map(item => <button key={item.key} type="button" aria-pressed={league === item.key} onClick={() => setLeague(item.key)}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {item.logo && <img src={item.logo} alt="" width={26} height={26} />}{item.label}</button>)}
      </div>}
    </div>
    <p role="status" aria-live="polite" className={styles.count}>{short ? `${visible.length} popular clubs. Search or open all ${rows.length}.` : `${matches.length} ${matches.length === 1 ? "club" : "clubs"}`}</p>
    {visible.length > 0 && <div className={styles.heads} aria-hidden="true"><span>Club</span>{labels.map(label => <span key={label}>{label}</span>)}<span>{total}</span></div>}
    <ul id="penalty-rows" className={styles.rows}>{visible.map(row => <li key={row.url} id={`club-${row.slug}`}>
      <Link href={row.url} prefetch={false}>
        <span className={styles.club}>
          {row.crest
            // eslint-disable-next-line @next/next/no-img-element
            ? <img src={row.crest} alt="" width={34} height={34} loading="lazy" /> : <i>{row.initials}</i>}
          <strong>{row.club}</strong></span>
        {labels.map((label, i) => <span key={label} className={i === 0 ? styles.taker : styles.deputy}>
          {row.players[i] ? <><PenaltyTakerPortrait name={row.players[i].name} src={row.players[i].photo} rank={i + 1} size={i === 0 ? "medium" : "small"} />
            <span><small>{label}</small>{row.players[i].name}{row.players[i].note && <em>{row.players[i].note}</em>}</span></> : <span className={styles.none}><small>{label}</small>{nobody}</span>}
        </span>)}
        <span className={styles.season}>{row.tally ? <><b>{row.tally.count}</b> {row.tally.text}</> : row.taken ? <><b>{row.scored}/{row.taken}</b> scored</> : "No penalty yet"}</span>
      </Link>
    </li>)}</ul>
    {!visible.length && <p className={styles.empty}>No club or taker with that name. {league !== "all" && <button type="button" onClick={() => setLeague("all")}>Search all leagues</button>}</p>}
    {short && <button type="button" className={styles.more} onClick={() => setOpen(true)}>Show all {rows.length} clubs</button>}
  </div>;
}
