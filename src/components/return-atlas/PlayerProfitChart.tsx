import { timeTicks } from "./profit-chart.mjs";
import styles from "./player-pages.module.css";

type Point = { low: number; high: number };

/** The profit curve as a plain picture: no script, readable by everyone. */
export default function PlayerProfitChart({ name, curve, band, dates, matches = curve.length }: { name: string; curve: number[]; band: Point[]; dates: { date: string }[]; matches?: number }) {
  const width = 1000, height = 260, values = [0, ...curve, ...band.flatMap(point => [point.low, point.high])];
  const rough = (Math.max(...values) - Math.min(...values)) / 4, scale = 10 ** Math.floor(Math.log10(rough)), unit = rough / scale;
  const step = (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10) * scale;
  const low = Math.floor(Math.min(...values) / step) * step, high = Math.ceil(Math.max(...values) / step) * step;
  const x = (index: number) => (width * (index + 1) / curve.length).toFixed(1), y = (value: number) => (height * (high - value) / (high - low)).toFixed(1);
  const lines = Array.from({ length: Math.round((high - low) / step) + 1 }, (_, i) => low + i * step), last = curve.at(-1)!;
  return <figure className={styles.chart}>
    <div className={styles.plot}>
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={`Running profit from backing ${name}, ending at ${last.toFixed(1)} units after ${matches} matches`}>
        {lines.map(value => <line key={value} x1="0" x2={width} y1={y(value)} y2={y(value)} className={Math.abs(value) < step / 2 ? styles.zero : styles.rule} />)}
        <polygon className={styles.band} points={`0,${y(0)} ${band.map((point, i) => `${x(i)},${y(point.high)}`).join(" ")} ${band.map((point, i) => `${x(i)},${y(point.low)}`).reverse().join(" ")}`} />
        <polyline className={last >= 0 ? styles.up : styles.down} points={`0,${y(0)} ${curve.map((value, i) => `${x(i)},${y(value)}`).join(" ")}`} />
      </svg>
      {lines.map(value => <span key={value} className={styles.unit} style={{ top: `${100 * (high - value) / (high - low)}%` }}>{Number(value.toFixed(1))}u</span>)}
      {timeTicks(dates).map(tick => <span key={tick.index} className={styles.year} style={{ left: `${100 * tick.index / curve.length}%` }}>{tick.label}</span>)}
    </div>
    <figcaption>Profit after each match, in date order. Shaded: where luck alone usually leaves the same bets.</figcaption>
  </figure>;
}
