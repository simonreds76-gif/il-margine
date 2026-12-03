import styles from "./appearance-role.module.css";

export default function AppearanceRole({ started }: { started: boolean | null }) {
  if (typeof started !== "boolean") return <span className={styles.unknown} aria-label="Starting role unavailable" title="Starting role unavailable">Role —</span>;
  return <span className={styles.badge} data-started={started}>
    <svg width="13" height="13" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {started ? <path d="m5.7 2.5-4.2 3 2.1 3.2 1.6-1v7.5h7.6V7.7l1.6 1 2.1-3.2-4.2-3C11.4 5.5 6.6 5.5 5.7 2.5Z"/> : <path d="M3 14h3.5c2 0 3-1.2 3-3V3.4M6 7l3.5-3.8L13 7"/>}
    </svg>{started ? "Started" : "Sub on"}
  </span>;
}
