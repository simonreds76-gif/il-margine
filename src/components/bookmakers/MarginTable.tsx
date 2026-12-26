"use client";

import { useState } from "react";
import BookmakerMark from "./BookmakerMark";
import styles from "./MarginTable.module.css";
import { bestPrice, bookName, costPer100, joinNames, lowestMargin, marginLeagues, type MarginRow, type BookmakerMargins } from "@/lib/bookmaker-margins";

const crest: Record<string, string> = { "premier-league": "epl" };

const Leader = ({ title, books, value }: { title: string; books: MarginRow[]; value: string }) => <div>
  <span className={styles.marks}>{books.slice(0, 3).map(row => <BookmakerMark key={row.book} name={bookName(row.book)} />)}</span>
  <div><h2>{title}</h2><strong>{joinNames(books)}</strong></div><b>{value}</b></div>;

/** Lowest margin first. Every league is measured on the same matches for every bookmaker. */
export default function MarginTable({ data }: { data: BookmakerMargins }) {
  const [league, setLeague] = useState("all");
  const group = data.groups[league] ?? data.groups.all, books = group.books, lowest = lowestMargin(group), best = bestPrice(group);
  const leagues = marginLeagues.filter(([id]) => data.groups[id]), split = leagues.some(([id]) => id !== "all" && data.groups[id].matches < data.groups.all.matches);
  const top = Math.max(...books.map(row => row.margin));
  return <section id="compare-margins" aria-label="Bookmaker margins compared">
    <div className={styles.answer} aria-live="polite">
      <Leader title="Lowest margin" books={lowest} value={`${lowest[0].margin.toFixed(1)}%`} />
      <Leader title={best.length > 1 ? "Have the best odds most often" : "Has the best odds most often"} books={best} value={`${best[0].best}%`} />
    </div>
    {split && <div className={styles.tabs} role="group" aria-label="League">{leagues.map(([id, name]) => <button key={id} type="button" aria-pressed={league === id} onClick={() => setLeague(id)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {id !== "all" && <img src={`/league-logos/${crest[id] ?? id}.png`} alt="" width={26} height={26} data-dark={id === "premier-league" || undefined} />}{name}</button>)}</div>}
    <table className={styles.table}><caption className="sr-only">Average margin on match odds by bookmaker, lowest first</caption>
      <thead><tr><th scope="col">Bookmaker</th><th scope="col" className={styles.bar}><span className="sr-only">Margin as a bar</span></th><th scope="col">Margin</th><th scope="col">Cost per £100</th><th scope="col">Best odds</th></tr></thead>
      <tbody>{books.map((row, i) => <tr key={row.book} data-place={i < books.length / 3 ? "low" : i < books.length * 2 / 3 ? "mid" : "high"}>
        <th scope="row"><span><i>{i + 1}</i><BookmakerMark name={bookName(row.book)} />{bookName(row.book)}</span></th>
        <td className={styles.bar} aria-hidden="true"><span className={styles.track}><i style={{ width: `${row.margin / top * 100}%` }} /></span></td>
        <td className={styles.margin}>{row.margin.toFixed(1)}%</td>
        <td className={styles.plain} data-label="Cost per £100">£{costPer100(row.margin).toFixed(2)}</td>
        <td className={styles.plain} data-label="Best odds">{row.best}%</td>
      </tr>)}</tbody></table>
    <p className={styles.key}><strong>Margin:</strong> how far the home, draw and away odds go above 100%. <strong>Cost per £100:</strong> what £100 of bets loses on average at that margin. <strong>Best odds:</strong> how often it had the highest odds, ties included. {group.matches} matches.</p>
  </section>;
}
