import Link from "next/link";
import { penaltyOrderLabels, penaltySummary, type PenaltyContext } from "./penalty-context";
import styles from "./tactical-pitch.module.css";

/**
 * The club's published order first, then what it means for this XI. Used unchanged by the daily board,
 * the fixture page and the club page so the two entries cannot disagree.
 */
export function PenaltyPanel({ club, penalty, lineup }: { club: string; penalty: PenaltyContext; lineup: string }) {
  const labels = penaltyOrderLabels(penalty);
  return <div className={styles.pen} data-state={penalty.state}>
    <h4>{club} penalties</h4>
    {penalty.order.length > 0 && <ol>{penalty.order.map((o, i) => <li key={o.name} data-in={o.inXI ?? undefined}>
      <span>{labels[i]}</span><b>{o.name}</b>{o.inXI === true && <em>starts</em>}{o.inXI === false && <em>not in XI</em>}</li>)}</ol>}
    <p>{penaltySummary(penalty, lineup)}</p>
    {penalty.href && <Link prefetch={false} href={penalty.href}>{club} penalty guide ↗</Link>}
  </div>;
}
