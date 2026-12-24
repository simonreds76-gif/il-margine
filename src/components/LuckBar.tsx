import styles from "./PopularPlayers.module.css";

const LOW = -30, HIGH = 25;
const at = (value: number) => `${((Math.min(HIGH, Math.max(LOW, value)) - LOW) / (HIGH - LOW)) * 100}%`;

/** The band is the range luck alone explains; the dot is the real return. Every bar uses the same scale. */
export default function LuckBar({ low, high, roi }: { low: number; high: number; roi: number }) {
  return <span className={styles.luck} data-outside={roi < low || roi > high} data-below={roi < low} aria-hidden="true">
    <i className={styles.zero} style={{ left: at(0) }} />
    <i className={styles.band} style={{ left: at(low), width: `calc(${at(high)} - ${at(low)})` }} />
    <i className={styles.dot} style={{ left: at(roi) }} />
  </span>;
}
