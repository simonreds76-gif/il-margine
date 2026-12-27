import Link from "next/link";
import ClubPenaltyLatestUpdates from "@/components/ClubPenaltyLatestUpdates";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PenaltyBoard from "@/components/PenaltyBoard";
import TakerTabs from "@/components/TakerTabs";
import RelatedLinks from "@/components/RelatedLinks";
import styles from "@/components/penalty-pages.module.css";
import type { ClubPenaltyLeague, ClubPenaltySeason } from "@/lib/club-penalty-takers";
import { clubSeasonPenalties } from "@/lib/club-season-penalties";
import { boardRow } from "@/lib/penalty-board";
import { newsDate, type PenaltyArticle } from "@/lib/penalty-news";
import { penaltyNews } from "@/lib/penalty-news-data";

type Props = { leagues: ClubPenaltyLeague[]; totalTeams: number; season: ClubPenaltySeason; latestNews: PenaltyArticle[] };

const POPULAR: Record<string, string[]> = {
  epl: ["Arsenal", "Chelsea", "Liverpool", "Manchester City", "Manchester United"],
  "serie-a": ["AC Milan", "Inter", "Juventus"],
  "la-liga": ["Barcelona", "Real Madrid"],
  bundesliga: ["Bayern Munich"],
  "ligue-1": ["Paris Saint Germain"],
};

export default function PenaltyTakersClient({ leagues, totalTeams, season, latestNews }: Props) {
  const rows = leagues.flatMap(league => league.teams.map(team => boardRow(team, league, clubSeasonPenalties(penaltyNews.articles, team.relativeUrl))));
  const popular = leagues.flatMap(league => league.teams.filter(team => POPULAR[league.key]?.includes(team.team)).map(team => team.relativeUrl));
  const recorded = penaltyNews.checkedThrough.slice(0, 10);
  return <div>
    <main className="site-container">
      <PageHeading title={`Club penalty takers ${season.label}`} icon="penalty" meta={<span>League penalties recorded to <time dateTime={recorded}>{newsDate(recorded)}</time></span>}>
        <p>Who takes the penalties at all {totalTeams} clubs in the top five leagues: first, second and third choice, and every league penalty taken this season.</p></PageHeading>
      <TakerTabs here="penalty-takers" />
      <PenaltyBoard rows={rows} first={popular} leagues={leagues.map(({ key, label, logoPath }) => ({ key, label, logo: logoPath }))} />
      <section id="league-guides" className={styles.section} aria-labelledby="leagues">
        <h2 id="leagues">By league</h2>
        <ul className={styles.guides}>{leagues.map(league => {
          const mine = rows.filter(row => row.league === league.key), taken = mine.reduce((sum, row) => sum + row.taken, 0), scored = mine.reduce((sum, row) => sum + row.scored, 0);
          return <li key={league.key}><Link href={`/penalty-takers/${league.key}`} prefetch={false}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={league.logoPath} alt="" width={46} height={46} loading="lazy" /><strong>{league.label}</strong>{mine.length} clubs<br />{scored} of {taken} penalties scored</Link></li>;
        })}</ul>
      </section>
      <ClubPenaltyLatestUpdates items={latestNews} teams={leagues.flatMap(league => league.teams)} />
      <section className={styles.section} aria-labelledby="rules">
        <h2 id="rules">How we set the order</h2>
        <ul className={styles.rules}>
          <li><h3>Real penalties decide</h3><p>What counts is who took it and whether the first choice was on the pitch. A big name alone does not.</p></li>
          <li><h3>A stand-in stays a stand-in</h3><p>One penalty taken while the first choice is off the pitch does not change the order.</p></li>
          <li><h3>A person checks</h3><p>We record new penalties automatically. The order only changes after someone has looked at the match.</p></li>
        </ul>
      </section>
      <RelatedLinks title="Useful next" links={[
        { href: "/penalty-news", title: "Penalty News", description: "A report on every league penalty." },
        { href: "/penalty-takers/methodology", title: "How we verify takers", description: "What changes an order, and what does not.", icon: "method" },
        { href: "/fair-odds-lab", title: "Fair Odds Lab", description: "Our goalscorer odds next to the bookmakers’." },
        { href: "/penalty-takers/world-cup-2026", title: "World Cup 2026 takers", description: "All 48 national teams, as they stood in June 2026.", icon: "football" },
      ]} />
    </main><Footer /></div>;
}
