import PenaltyTakerPortrait from "@/components/PenaltyTakerPortrait";
import { setPieceQuestions, type ClubSetPieceRow } from "@/lib/club-set-pieces";
import Link from "next/link";
import { newsDate } from "@/lib/penalty-news";
import { SET_PIECE_KINDS, type SetPieceKind } from "@/lib/set-piece-pages";
import { setPiecePortrait } from "@/lib/set-piece-portrait";
import styles from "./penalty-pages.module.css";

/** Who takes the club's free kicks and corners. Counts only: they say nothing about the penalty order. */
export default function ClubSetPieces({ club, row, crest, league }: { club: string; row: ClubSetPieceRow; crest: string; league: { key: string; label: string } }) {
  return <section id="set-pieces" className={styles.section} aria-labelledby="set-piece-takers">
    <h2 id="set-piece-takers">{club} free-kick and corner takers</h2>
    <div className={styles.setPieces}>{setPieceQuestions(club, row).map(({ question, answer, count }) => <div key={question} className={styles.panel}>
      <h3>{question}</h3>
      <p>{answer}</p>
      {count.takers.length ? <ol>{count.takers.map((taker, index) => <li key={taker.id}>
        <PenaltyTakerPortrait name={taker.name} src={setPiecePortrait(taker, club, crest)} rank={index + 1} size="medium" />
        <div><strong>{taker.name}</strong><small>Last one {newsDate(taker.last)}</small></div>
        <span><b>{taker.taken}</b>{taker.goals ? `${taker.goals} scored` : null}</span>
      </li>)}</ol> : null}
    </div>)}</div>
    <p>League matches to <time dateTime={row.through}>{newsDate(row.through)}</time>. Free kicks count when they are shot straight at goal, not when they are crossed.</p>
    <p className={styles.compare}>Compare every club: {(Object.keys(SET_PIECE_KINDS) as SetPieceKind[]).map((kind, i) => <span key={kind}>{i ? " and " : ""}<Link href={`/${SET_PIECE_KINDS[kind].slug}/${league.key}`} prefetch={false}>{league.label} {SET_PIECE_KINDS[kind].many}</Link></span>)}.</p>
  </section>;
}
