"use client";

import { useState } from "react";
import styles from "./player-pages.module.css";
import wta from "./wta-pages.module.css";

type Luck = { low: number; high: number; position: "inside" | "above" | "below" } | null;
type Line = { id: string; label: string; bets: number; wins: number; losses: number; profit: number; roi: number | null; expectedWins: number; winsAbove: number; luck: Luck };
type Group = { key: string; label: string; bets: number; sides: Line[]; bands: Line[] };
export type OddsView = { id: string; tour: string; book: string; note: string; sides: Line[]; bands: Line[]; splits: Record<string, Group[]> };

const signed = (value: number, digits = 1) => { const text = value.toFixed(digits); return Number(text) > 0 ? `+${text}` : Number(text) === 0 ? text.replace("-", "") : text; };
const range = { inside: "Within variance", above: "Above variance", below: "Below variance" };
const splitNames: Record<string, string> = { none: "Whole sample", season: "By season", surface: "By surface", level: "By level", round: "By round" };

function Table({ first, rows, caption }: { first: string; rows: Line[]; caption: string }) {
  return <div className={wta.scroll}><table aria-label={caption}>
    <thead><tr><th scope="col">{first}</th><th scope="col">Bets</th><th scope="col" className={styles.wide}>Won–lost</th><th scope="col" className={styles.wide}>Wins vs expected</th><th scope="col">Profit</th><th scope="col">ROI</th><th scope="col" className={styles.wide}>Against variance</th></tr></thead>
    <tbody>{rows.map(row => <tr key={row.id} data-small={row.bets < 30 || undefined}><th scope="row">{row.label}</th><td>{row.bets.toLocaleString("en-GB")}</td>
      <td className={styles.wide}>{row.wins}–{row.losses}</td><td className={styles.wide}>{row.bets ? signed(row.winsAbove) : "–"}</td><td>{row.bets ? `${signed(row.profit)}u` : "–"}</td>
      <td data-tone={row.bets ? (row.profit >= 0 ? "up" : "down") : undefined}>{row.roi === null ? "–" : `${signed(row.roi)}%`}</td>
      <td className={styles.wide}>{row.luck ? `${range[row.luck.position]} (${signed(row.luck.low)}% to ${signed(row.luck.high)}%)` : "Too few bets"}</td></tr>)}</tbody>
  </table></div>;
}

/** Tables are worked out when the site is built. This only chooses which one to show. */
export default function WtaOddsClient({ views }: { views: OddsView[] }) {
  const [id, setId] = useState(views[0].id);
  const [split, setSplit] = useState("none");
  const view = views.find(item => item.id === id) ?? views[0];
  const groups: Group[] = split === "none" ? [{ key: "all", label: "", bets: 0, sides: view.sides, bands: view.bands }] : view.splits[split];
  return <>
    <div className={wta.controls}>
      <label>Tour and bookmaker<select value={id} onChange={event => { setId(event.target.value); }}>{views.map(item => <option key={item.id} value={item.id}>{item.tour} · {item.book}</option>)}</select></label>
      <label>Split<select value={split} onChange={event => setSplit(event.target.value)}>{Object.entries(splitNames).filter(([key]) => key === "none" || view.splits[key]?.length > 1).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    </div>
    <p className={wta.price} role="status"><strong>{view.tour}, {view.book} prices.</strong> {view.note}</p>
    {groups.map(group => <section key={group.key} className={styles.panel} aria-label={group.label || "Whole sample"}>
      <h2>{group.label ? `${group.label}: favourites and underdogs` : "Favourites and underdogs"}</h2>
      <Table first="Bet" rows={group.sides} caption={`${view.tour} ${group.label} favourites and underdogs at ${view.book} prices`} />
      <h2 style={{ marginTop: 24 }}>{group.label ? `${group.label}: by the player’s price` : "By the player’s price"}</h2>
      <Table first="Her price" rows={group.bands} caption={`${view.tour} ${group.label} returns by price band at ${view.book} prices`} />
    </section>)}
  </>;
}
