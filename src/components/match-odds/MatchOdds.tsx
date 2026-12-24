import { moveOf, wholeChances, type MatchOdds } from '@/lib/match-odds';
import styles from './MatchOdds.module.css';

const marks: Record<string, string> = {
  Bet365: 'comparison/b3.svg', 'William Hill': 'comparison/wh.svg', Unibet: 'comparison/un.svg', Betfred: 'comparison/fr.svg',
  Ladbrokes: 'comparison/ld.svg', BetVictor: 'comparison/vc.svg', 'Sky Bet': 'comparison/sk.svg', 'Paddy Power': 'comparison/pp.svg',
  Pinnacle: 'pinnacle.png', Grosvenor: 'grosvenor.svg', '888sport': '888sport.svg', Betfair: 'betfair.png',
};
export function BookMark({ book, named = false }: { book: string; named?: boolean }) {
  const src = marks[book];
  // Local marks of 1 to 9 KB; an image service would only add cost.
  // eslint-disable-next-line @next/next/no-img-element
  return <span className={styles.book} title={book}>{src && <img src={`/bookmakers/${src}`} alt={named ? '' : book} width={24} height={24} loading="lazy" />}{(named || !src) && <span>{book}</span>}</span>;
}
const spoken = (move: number) => move < 0 ? `, shortened ${Math.abs(move).toFixed(0)}% since opening` : move > 0 ? `, drifted ${move.toFixed(0)}% since opening` : '';
export function Move({ value }: { value: number }) {
  return <span className={styles.move} data-way={value < 0 ? 'in' : value > 0 ? 'out' : 'flat'} aria-hidden="true">{value === 0 ? 'No move' : <><svg viewBox="0 0 8 6" width="8" height="6"><path d={value < 0 ? 'M0 0h8L4 6z' : 'M0 6h8L4 0z'} fill="currentColor" /></svg>{Math.abs(value).toFixed(0)}%</>}</span>;
}

/** Best home, draw and away odds, who offers them, and how the market moved. The same boxes on every page. */
export function OddsBoxes({ odds, names, labels = false }: { odds: MatchOdds; names: [string, string]; labels?: boolean }) {
  const sides = [names[0], 'Draw', names[1]];
  return <span className={styles.boxes} role="group" aria-label="Best odds">
    {odds.top.map((offers, i) => {
      const move = moveOf(odds, i);
      return <span className={styles.box} data-way={move < 0 ? 'in' : 'flat'} key={i}>
        {labels && <span className={styles.side} aria-hidden="true">{sides[i]}</span>}
        <span className="sr-only">{sides[i]} {offers[0].odds.toFixed(2)} at {offers[0].book}{spoken(move)}. </span>
        <b aria-hidden="true">{offers[0].odds.toFixed(2)}</b>
        <span aria-hidden="true"><BookMark book={offers[0].book} /></span>
        <Move value={move} />
      </span>;
    })}
  </span>;
}
/** Tennis: one bookmaker's odds for the two players, until we may compare several. */
export function PlayerOdds({ odds, names, book }: { odds: number[]; names: [string, string]; book: string }) {
  return <span className={styles.boxes} data-two="true" role="group" aria-label={`${book} odds`}>{odds.map((value, i) => <span className={styles.box} data-way="flat" key={i}>
    <span className={styles.side} aria-hidden="true">{names[i]}</span><span className="sr-only">{names[i]} {value.toFixed(2)} at {book}. </span>
    <b aria-hidden="true">{value.toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 3 })}</b><span aria-hidden="true"><BookMark book={book} /></span>
  </span>)}</span>;
}
/** Kept the size of the boxes, so the page does not jump when odds arrive. */
export function OddsPending({ ready, text = 'No odds yet' }: { ready: boolean; text?: string }) {
  return <span className={styles.pending} data-loading={!ready}>{ready ? text : <span className="sr-only">Loading odds</span>}</span>;
}
export function ChanceBar({ odds, names }: { odds: MatchOdds; names: [string, string] }) {
  const whole = wholeChances(odds.chance);
  return <span className={styles.chance}>
    <span className="sr-only">Chance with the margin removed: {names[0]} {whole[0]}%, draw {whole[1]}%, {names[1]} {whole[2]}%. </span>
    <span className={styles.bar} aria-hidden="true">{whole.map((value, i) => <i key={i} data-side={i} style={{ flexGrow: value }} />)}</span>
    <span className={styles.percent} aria-hidden="true">{whole.map((value, i) => <span key={i}>{value}%</span>)}</span>
  </span>;
}
export function FormMarks({ results }: { results: string }) {
  const word: Record<string, string> = { W: 'win', D: 'draw', L: 'loss' };
  return <span className={styles.form}><span className="sr-only">Latest first: {[...results].map(r => word[r]).join(', ')}. </span>{[...results].map((r, i) => <i key={i} data-result={r} aria-hidden="true">{r}</i>)}</span>;
}
