import Link from "next/link";
import { NewsOutcome } from "@/components/PenaltyNewsFeed";
import { newsDate, type PenaltyArticle } from "@/lib/penalty-news";
import styles from "./PenaltyNews.module.css";

/** Reports as a short list, one line each. */
export default function PenaltyReportRows({ reports }: { reports: PenaltyArticle[] }) {
  return <ul className={styles.rows}>{reports.map(a => <li key={a.id}><Link href={`/penalty-news/${a.slug}`} prefetch={false}>
    <span><strong>{a.title}</strong><small><time dateTime={a.date}>{newsDate(a.date)}</time>, {a.minute}&rsquo;</small></span><NewsOutcome outcome={a.outcome} /></Link></li>)}</ul>;
}
