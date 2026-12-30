import styles from "./board.module.css";
import { afterMove, heldText } from "./after-move";
import { pointsText } from "./DeskParts";
import { spanText } from "./OddsChart";
import { displayedLimit, moveKey, percent, price, utcClock, utcDate, utcStamp } from "./desk";
import type { DeskMove } from "./desk";
import type { Limit } from "./types";

const SHOWN = 8;
const cap = (limit?: Limit) => limit ? displayedLimit(limit.amount, limit.currency) : "—";

/** The selection once the move was seen: did it hold, what came next, and what could be staked at each step. */
export function AfterMove({ move, siblings, onChoose }: { move: DeskMove; siblings: DeskMove[]; onChoose: (move: DeskMove) => void }) {
  const after = afterMove(move);
  const later = siblings.filter(d => d !== move && Date.parse(d.after) > Date.parse(move.after))
    .sort((a, b) => Date.parse(b.after) - Date.parse(a.after));
  const steps = after ? [...after.steps].reverse() : [];
  const row = (step: (typeof steps)[number]) => <tr key={step.time}>
    <td><time dateTime={step.time}>{utcDate(step.time) === utcDate(move.after) ? "" : utcDate(step.time) + " · "}{utcClock(step.time, true)}</time></td>
    <td>{price(step.from)} → <b>{price(step.to)}</b></td>
    <td data-way={step.to < step.from ? "shorter" : "longer"}>{percent(100 * (step.to / step.from - 1))}</td>
    <td>{cap(step.limit)}</td>
  </tr>;
  return <section className={styles.after} aria-label="After the move" data-role="after-move">
    <h3>After the move
      <small>{after
        ? "since " + utcClock(move.after, true) + ", last read " + utcStamp(after.last, true) + " (" + spanText(Date.parse(after.last) - Date.parse(move.after)) + ")"
        : "no later scan of this selection yet"}</small>
    </h3>
    {after && <>
      <dl className={styles.timing}>
        <div><dt>Odds then and now</dt><dd>{price(move.new)} → {price(after.now)}
          <small>{after.now === move.new ? "same as at the move" : percent(100 * (after.now / move.new - 1)) + " since"}</small></dd></div>
        <div><dt>Move still there</dt><dd>{after.held === null ? "—" : heldText(after.held)}
          <small>from {price(move.old)} before the move</small></dd></div>
        <div><dt>Range since</dt><dd>{after.low === after.high ? price(after.low) : price(after.low) + " to " + price(after.high)}
          <small>{after.partial ? "at least " : ""}{after.steps.length} {after.steps.length === 1 ? "change" : "changes"}</small></dd></div>
        <div><dt>Max bet then and now</dt><dd>{cap(after.limitThen)} → {cap(after.limitNow)}
          <small>{!after.limitThen || !after.limitNow || after.limitThen.currency !== after.limitNow.currency ? "not recorded at both"
            : after.limitNow.amount > after.limitThen.amount ? "the book takes more now"
            : after.limitNow.amount < after.limitThen.amount ? "the book takes less now" : "unchanged"}</small></dd></div>
      </dl>
      {steps.length > 0 && <div className={styles.scroll}>
        <table className={styles.table}>
          <thead><tr><th scope="col">Time (UTC)</th><th scope="col">Odds</th><th scope="col">Change</th><th scope="col">Max bet</th></tr></thead>
          <tbody>{steps.slice(0, SHOWN).map(row)}</tbody>
        </table>
        {steps.length > SHOWN && <details className={styles.fold}>
          <summary>{steps.length - SHOWN} earlier {steps.length - SHOWN === 1 ? "change" : "changes"}</summary>
          <table className={styles.table}><tbody>{steps.slice(SHOWN).map(row)}</tbody></table>
        </details>}
      </div>}
    </>}
    {later.length > 0 && <p className={styles.afterOthers}>Other drops in this match since:{" "}
      {later.slice(0, 6).map(d => <button type="button" key={moveKey(d)} onClick={() => onChoose(d)}>
        {utcClock(d.after)} {d.player}{d.market && d.market !== "winner" ? "" : " to win"} {pointsText(d)}
      </button>)}
      {later.length > 6 && <span>and {later.length - 6} more in the list</span>}
    </p>}
  </section>;
}
