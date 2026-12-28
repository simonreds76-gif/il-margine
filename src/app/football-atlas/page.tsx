import { studioMetadata } from "@/lib/share-studio-metadata";
import RelatedLinks from "@/components/RelatedLinks";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import frame from "@/components/ResearchPage.module.css";
import type { Metadata } from 'next';
import Link from 'next/link';
import Footer from '@/components/Footer';
import SeasonLeaders from '@/components/football-atlas/SeasonLeaders';
import ClubPageLinks from '@/components/football-atlas/ClubPageLinks';
import FootballAtlasClient from '@/components/football-atlas/FootballAtlasClient';
import about from '@/components/football-atlas/ClubReturns.module.css';
import championship from '@/data/covered-leagues-release.json';
import second from '@/data/second-divisions.json';
import release from '@/data/football-atlas-release.json';
import './football-atlas.css';
export const dynamic = 'force-static';
export const revalidate = false;
const url = 'https://ilmargine.bet/football-atlas';
const title = 'Football Club Betting Returns: ROI, Profit and Variance';
const description = 'What a level bet on every club would have returned since 2012: ROI, profit, wins against the odds and whether variance explains it. Ten leagues.';
export const metadata: Metadata = {
    title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
  ...studioMetadata("football-atlas"),
};
const day = (value: string) => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`));
export default function FootballAtlasPage() {
    const held = (release as typeof release & { historyHolds?: { held?: number } }).historyHolds?.held ?? 0;
    return <div className="min-h-screen bg-[#0f1117] text-slate-100"><script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ '@context': 'https://schema.org', '@type': 'WebApplication', '@id': `${url}#application`, name: 'Return Atlas Football', url, description, applicationCategory: 'SportsApplication', operatingSystem: 'Web', isAccessibleForFree: true, publisher: { '@type': 'Organization', name: 'Il Margine', url: 'https://ilmargine.bet' } }) }} /><main className={`football-atlas ${frame.page}`}><AtlasPageHeader edition="football" description="What 1u on every match would have returned, club by club, and whether variance explains it." />
    <SeasonLeaders />
    <FootballAtlasClient indexUrl={release.indexUrl} />
    <ClubPageLinks />
    <section className={about.about} id="football-method">
      <h2>How club returns work</h2>
      <p>Each bet risks 1u at the recorded odds, on the club, the draw or its opponent. A win at 2.50 makes 1.50u; a loss costs 1u. A draw loses a bet on either club. Results are settled after 90 minutes plus stoppage time.</p>
      <details><summary>Is a high ROI skill or luck?</summary><p>Usually luck. We take the bookmaker margin out of the three odds to get each result&apos;s chance, then add those chances up: that is how many bets the odds expected to win. The variance range comes from the same chances. We give no verdict under 30 bets. With more than a hundred clubs in a table, a few will finish outside the range by chance alone.</p></details>
      <details><summary>Which matches and odds are included?</summary><p>{release.matches.toLocaleString('en-GB')} league matches from the Premier League, La Liga, Serie A, Bundesliga and Ligue 1 since 2012/13, through {day(release.through)}. Second divisions have their own buttons and records: {[{ name: 'Championship', ...championship }, ...Object.values(second.leagues)].map(l => `${l.name} (${l.priced.toLocaleString('en-GB')} matches, through ${day(l.through)})`).join(', ')}. Regular season only: cups, play-offs and European matches are left out.</p><p>Older matches use Pinnacle closing odds. Recent top-five and Championship ones use the last checked odds within 30 minutes of kick-off; the other second divisions use bet365 closing odds since July 2025. Where Pinnacle is missing, a checked bet365 pre-match price may be used, and the match list says so. Odds at the time may not have been available at your stake.</p>{held > 0 && <p>{held} match{held === 1 ? ' is' : 'es are'} still being checked and not counted yet.</p>}</details>
      <details><summary>What do favourite, underdog and the odds filter describe?</summary><p>Always the named club. The favourite has shorter odds to win than its opponent, and can still be above 2.00. Preset odds ranges include the lower number and stop before the higher one: 2.50 belongs to 2.50 to 3.00. Your own range includes both ends.</p></details>
      <details><summary>Why no double chance or handicap?</summary><p>They need their own recorded odds, and we do not make up past prices. The <Link prefetch={false} href="/calculator/football">football fair odds calculator</Link> turns three match odds into double chance and draw no bet.</p></details>
      <p><Link href="/faq#return-atlas" prefetch={false}>More questions and worked examples</Link></p>
    </section>
    <RelatedLinks title="Keep researching the fixture." links={[
  { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Coming matches with past meetings and records." },
  { href: "/manager-atlas", title: "Manager Return Atlas", description: "Follow managers across clubs and compare their head to head records." },
  { href: "/calculator/football", title: "Football fair odds", description: "Explore double chance and draw no bet prices." },
  { href: "/player-props", title: "Football tips & results", description: "Published player selections by competition." },
]} /></main><Footer /></div>;
}
