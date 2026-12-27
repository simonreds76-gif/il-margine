import PenaltyTakerPortrait from "@/components/PenaltyTakerPortrait";
import { setPieceQuestions, type ClubSetPieceRow } from "@/lib/club-set-pieces";
import { localFootballPortrait } from "@/lib/local-football-portrait";
import { newsDate } from "@/lib/penalty-news";
import styles from "./penalty-pages.module.css";

/** Who takes the club's free kicks and corners. Counts only: they say nothing about the penalty order. */
export default function ClubSetPieces({ club, row, crest }: { club: string; row: ClubSetPieceRow; crest: string }) {
  return <section id="set-pieces" className={styles.section} aria-labelledby="set-piece-takers">
    <h2 id="set-piece-takers">{club} free-kick and corner takers</h2>
    <div className={styles.setPieces}>{setPieceQuestions(club, row).map(({ question, answer, count }) => <div key={question} className={styles.panel}>
      <h3>{question}</h3>
      <p>{answer}</p>
      {count.takers.length ? <ol>{count.takers.map((taker, index) => <li key={taker.id}>
        <PenaltyTakerPortrait name={taker.name} src={localFootballPortrait(taker.name, [club])?.src ?? (crest || null)} rank={index + 1} size="medium" />
        <div><strong>{taker.name}</strong><small>Last one {newsDate(taker.last)}</small></div>
        <span><b>{taker.taken}</b>{taker.goals ? `${taker.goals} scored` : null}</span>
      </li>)}</ol> : null}
    </div>)}</div>
    <p>League matches to <time dateTime={row.through}>{newsDate(row.through)}</time>. Free kicks count when they are shot straight at goal, not when they are crossed.</p>
  </section>;
}
