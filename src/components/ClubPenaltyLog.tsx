import Link from 'next/link';
import FixturePhoto from './FixturePhoto';
import { penaltyNews } from '@/lib/penalty-news-data';
import { newsDate, outcomeLabel } from '@/lib/penalty-news';
import { recordedClubPenalties } from '@/lib/penalty-growth-pilot';
import styles from './ClubPenaltyLog.module.css';

export default function ClubPenaltyLog({ clubUrl, club }: { clubUrl: string; club: string }) {
  const reports = recordedClubPenalties(penaltyNews.articles, clubUrl, penaltyNews.coverageStart);
  if (!reports.length) return null;
  return <section id="recorded-penalties" className={styles.log} aria-labelledby="penalty-log-heading">
    <h2 id="penalty-log-heading">Match reports for {club}</h2>
    <p>Our reports start on <time dateTime={penaltyNews.coverageStart}>{newsDate(penaltyNews.coverageStart)}</time>.</p>
    <ol className={styles.rows}>{reports.slice(0, 10).map(a => <li key={`${a.matchId}:${a.eventId}`}>
        <Link prefetch={false} href={`/penalty-news/${a.slug}`} className={styles.row}>
          <FixturePhoto src={a.portrait} size={48} className={styles.portrait} fallback={<span aria-hidden="true">{a.player.split(/\s+/).map(word => word[0]).slice(0, 2).join('')}</span>} />
          <div className={styles.detail}>
            <span className={styles.meta}><time dateTime={a.date}>{newsDate(a.date)}</time>, {a.leagueLabel}</span>
            <strong className={styles.player}>{a.player}</strong>
            <span className={styles.match}>{a.home} {a.homeScore}–{a.awayScore} {a.away}</span>
          </div>
          <div className={styles.result}><span className={a.outcome === 'scored' ? styles.scored : styles.notScored}>{outcomeLabel[a.outcome] ?? 'See report'}</span><span>{a.minute}′</span></div>
        </Link>
      </li>)}</ol>
    <Link href="/penalty-news#reports" prefetch={false} className={styles.archive}>{reports.length > 10 ? "The ten latest. See all penalty reports" : "See all penalty reports"}</Link>
  </section>;
}
