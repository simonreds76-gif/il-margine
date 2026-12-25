import Link from "next/link";
import PenaltyReportRows from "@/components/PenaltyReportRows";
import { penaltyNews } from "@/lib/penalty-news-data";
import styles from "./PenaltyNews.module.css";

export default function ClubPenaltyReports({ clubUrl, club }: { clubUrl: string; club: string }) {
  const reports = penaltyNews.articles.filter(a => a.clubUrl === clubUrl).sort((a, b) => b.kickoff.localeCompare(a.kickoff) || b.eventId.localeCompare(a.eventId, "en", { numeric: true })).slice(0, 3);
  if (!reports.length) return null;
  return <section className={styles.section} aria-labelledby="club-penalty-reports">
    <h2 id="club-penalty-reports">Latest penalties for {club}</h2>
    <PenaltyReportRows reports={reports} />
    <p><Link href="/penalty-news" prefetch={false}>All penalty reports</Link></p>
  </section>;
}
