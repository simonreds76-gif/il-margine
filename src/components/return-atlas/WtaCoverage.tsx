import { bookNote } from "./wta-data.mjs";
import styles from "./wta-pages.module.css";

type Cover = { completed: number; pinnacle: number; pinnacleClose: number; pinnacleArchive: number; bet365: number; void: number };
type Book = { label: string; kind: string; source: string; first: string; last: string; matches: number };
export type WtaTour = { tour: string; matches: number; players: number; years: number[]; coverage: Record<string, Cover>; books: Record<string, Book> };

const share = (part: number, whole: number) => whole ? `${(100 * part / whole).toFixed(0)}%` : "–";

/** Which book, which kind of price, which dates, and how many finished matches have a price. */
export default function WtaCoverage({ tour }: { tour: WtaTour }) {
  const bet365 = Boolean(tour.books.bet365), filled = Object.values(tour.coverage).some(year => year.pinnacleArchive);
  return <>
    {Object.values(tour.books).map(book => <p key={book.label} className={styles.price}><strong>{book.label}.</strong> {bookNote(book).slice(book.label.length + 2)}</p>)}
    <div className={styles.scroll}><table className={styles.cover} aria-label={`${tour.tour} price cover by season`}>
      <thead><tr><th scope="col">Season</th><th scope="col">Finished matches</th><th scope="col">Pinnacle price</th>{filled && <th scope="col">of which Tennis-Data</th>}{bet365 && <th scope="col">Bet365 price</th>}<th scope="col">Void (retired)</th></tr></thead>
      <tbody>{Object.entries(tour.coverage).map(([year, c]) => <tr key={year}><th scope="row">{year}</th><td>{c.completed.toLocaleString("en-GB")}</td>
        <td>{c.pinnacle.toLocaleString("en-GB")} ({share(c.pinnacle, c.completed)})</td>{filled && <td>{c.pinnacleArchive.toLocaleString("en-GB")}</td>}
        {bet365 && <td>{c.bet365.toLocaleString("en-GB")} ({share(c.bet365, c.completed)})</td>}<td>{c.void}</td></tr>)}</tbody>
    </table></div>
  </>;
}
