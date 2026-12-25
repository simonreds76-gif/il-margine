import Link from "next/link";
import { newsDate, outcomeLabel, type PenaltyArticle } from "@/lib/penalty-news";
import type { ClubPenaltyTeam } from "@/lib/club-penalty-takers";
import styles from "./penalty-pages.module.css";

type Props = { items: PenaltyArticle[]; teams: ClubPenaltyTeam[]; title?: string };

export default function ClubPenaltyLatestUpdates({ items, teams, title = "Latest penalties" }: Props) {
  if (!items.length) return null;
  const firstChoices = new Map(teams.filter(team => team.hierarchyDepth > 0).map(team => [team.relativeUrl, team.primary]));
  return <section id="latest-penalty-taker-updates" className={styles.section} aria-labelledby="latest-penalties">
    <div className={styles.sectionHead}><h2 id="latest-penalties">{title}</h2><Link href="/penalty-news#reports" prefetch={false}>All penalty reports</Link></div>
    <ol className={styles.latest}>{items.map(report => <li key={report.slug}>
      <p className={styles.when}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {report.crest && <img src={report.crest} alt="" width={34} height={34} loading="lazy" />}
        <span><b>{report.club}</b><br /><time dateTime={report.date}>{newsDate(report.date)}</time>, {report.leagueLabel}</span></p>
      <h3><Link href={`/penalty-news/${report.slug}`} prefetch={false}>{report.title}</Link></h3>
      <p>{outcomeLabel[report.outcome]}{report.minute && `, ${report.minute}′`}</p>
      <p className={styles.order}>{firstChoices.has(report.clubUrl) && <>First choice: <b>{firstChoices.get(report.clubUrl)}</b><br /></>}<Link href={report.clubUrl} prefetch={false}>{report.club} penalty order</Link></p>
    </li>)}</ol>
  </section>;
}
