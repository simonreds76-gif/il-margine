import Link from "next/link";
import LuckBar from "@/components/LuckBar";
import PlayerProfitChart from "@/components/return-atlas/PlayerProfitChart";
import { chartDates, clubRecordAnswer, signed, type ClubLine, type ClubRecord } from "@/lib/club-records";
import { VARIANCE_RANGE, rangeLabel } from "@/lib/variance-range.mjs";
import styles from "./ClubRecordPanel.module.css";

const tone = (value: number) => value >= 0 ? "up" : "down";
function Lines({ title, first, rows }: { title: string; first: string; rows: ClubLine[] }) {
  return <div><h3>{title}</h3><table>
    <thead><tr><th scope="col">{first}</th><th scope="col">Bets</th><th scope="col">Won vs expected</th><th scope="col">Profit</th><th scope="col">ROI</th></tr></thead>
    <tbody>{rows.filter(row => row.bets).map(row => <tr key={row.label} data-small={row.bets < 10 || undefined}><th scope="row">{row.label}</th><td>{row.bets}</td><td>{signed(row.wonAbove)}</td><td>{signed(row.profit)}u</td><td data-tone={tone(row.roi)}>{signed(row.roi)}%</td></tr>)}</tbody>
  </table></div>;
}

/** The club's record against the odds: plain HTML, so it reads without script. */
export default function ClubRecordPanel({ record, name }: { record: ClubRecord; name: string }) {
  const verdict = record.luck && rangeLabel[record.luck.position];
  return <section id="betting-record" className={styles.panel} aria-labelledby="betting-record-title">
    <h2 id="betting-record-title">{name} betting record</h2>
    <p>{clubRecordAnswer(record, name)}{record.luck && ` ${VARIANCE_RANGE}`}</p>
    <dl className={styles.stats}>
      <div><dt>ROI</dt><dd data-tone={tone(record.roi)}>{signed(record.roi)}%</dd>{record.luck && <dd><LuckBar low={record.luck.low} high={record.luck.high} roi={record.roi} />{verdict}</dd>}</div>
      <div><dt>Profit at 1u a match</dt><dd data-tone={tone(record.profit)}>{signed(record.profit)}u</dd></div>
      <div><dt>Won vs expected</dt><dd data-tone={tone(record.wonAbove)}>{signed(record.wonAbove)}</dd><dd>{record.wins} won, {record.expected.toFixed(1)} expected by the odds</dd></div>
      <div><dt>Bets</dt><dd>{record.bets}</dd></div>
    </dl>
    {record.chart.length > 1 && <PlayerProfitChart name={name} curve={record.chart.map(point => point[1])} band={record.chart.map(([, , low, high]) => ({ low, high }))} dates={chartDates(record.chart)} matches={record.bets} />}
    <div className={styles.tables}><Lines title="Where it came from" first="1u on" rows={record.ways} /><Lines title="By season" first="Season" rows={record.seasons} /></div>
    <div className={styles.actions}><Link href={`/football-atlas?club=${encodeURIComponent(record.name)}`} prefetch={false}>Filter this record</Link><Link href="/football-atlas" prefetch={false}>Compare every club</Link><Link href={`/football-atlas/most-profitable-teams#${record.league}`} prefetch={false}>Most profitable teams this season</Link></div>
    <p className={styles.note}>Top-division league matches at recorded odds. The favourite has the shorter odds to win. Rows with fewer than 10 bets are dimmed. Past results, not a forecast. 18+</p>
  </section>;
}
