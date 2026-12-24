import { studioMetadata } from "@/lib/share-studio-metadata";
import RelatedLinks from "@/components/RelatedLinks";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import frame from "@/components/ResearchPage.module.css";
import type { Metadata } from 'next';
import Link from 'next/link';
import Footer from '@/components/Footer';
import EditorialIcon from '@/components/EditorialIcon';
import FootballAtlasClient from '@/components/football-atlas/FootballAtlasClient';
import { FootballAtlasGuide } from '@/components/football-atlas/FootballAtlasGuide';
import release from '@/data/football-atlas-release.json';
import './football-atlas.css';
export const dynamic = 'force-static';
export const revalidate = false;
const url = 'https://ilmargine.bet/football-atlas';
const title = 'Return Atlas Football: Club ROI & Betting History';
const description = 'Explore football betting returns at recorded prices across the Premier League, Serie A, La Liga, Bundesliga and Ligue 1. Filter seasons, venue, favourites, underdogs and odds ranges.';
export const metadata: Metadata = {
    title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
  ...studioMetadata("football-atlas"),
};
export default function FootballAtlasPage() {
    const heldMatches = (release as typeof release & { historyHolds?: { held?: number } }).historyHolds?.held ?? 0;
    return <div className="min-h-screen bg-[#0f1117] text-slate-100"><script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ '@context': 'https://schema.org', '@type': 'WebApplication', '@id': `${url}#application`, name: 'Return Atlas Football', url, description, applicationCategory: 'SportsApplication', operatingSystem: 'Web', isAccessibleForFree: true, publisher: { '@type': 'Organization', name: 'Il Margine', url: 'https://ilmargine.bet' } }) }} /><main className={`football-atlas ${frame.page}`}><AtlasPageHeader edition="football" description="Compare club, draw and opponent returns at recorded odds. Explore past league matches by season, venue and price.">
 <details className={frame.help}><summary>How it works &amp; coverage</summary><p>League matches only. Pinnacle prices with labelled, reviewed fallbacks. One unit per bet. Archive checked {release.checkedAt.slice(0, 10)}. Latest priced match {release.through}.</p>{heldMatches > 0 && <p role="status">{heldMatches} club match{heldMatches === 1 ? ' is' : 'es are'} still under review. Verified matches are available; the latest match date does not mean every earlier match is included.</p>}<FootballAtlasGuide /></details>
 </AtlasPageHeader>

    <FootballAtlasClient indexUrl={release.indexUrl}/>
 <section className="fa-method" id="football-method"><p className="fa-eyebrow">Understand the numbers</p><h2>Three outcomes. Every result counts.</h2><div className="fa-method-grid"><div><EditorialIcon name="markets" className="fa-method-icon"/><h3>Back a team, the draw or its opponent</h3><p>A team-win bet loses if the match is drawn. Back draw uses the actual recorded draw price. All results are settled after 90 minutes plus stoppage time.</p></div><div><EditorialIcon name="compare" className="fa-method-icon"/><h3>Compare like with like</h3><p>Favourite and underdog compare the named team’s win price with its opponent’s. A favourite can be above 2.00. Season, venue and odds filters narrow the same record together.</p></div><div><EditorialIcon name="bankroll" className="fa-method-icon"/><h3>Returns at a constant stake</h3><p>Each bet risks 1u. A win at 2.50 makes 1.50u profit; a loss costs 1u. ROI is total profit divided by stakes. Team W/D/L and betting wins/losses are shown separately.</p></div></div>
 <details><summary>Which matches and prices are included?</summary><p>This archive contains {release.matches.toLocaleString('en-GB')} priced matches among {release.fixtures.toLocaleString('en-GB')} completed league fixtures in the loaded archive. The original archive covers Premier League, Serie A, La Liga, Bundesliga and Ligue 1. Choose Include Championship to add its regular-season club meetings since 2012/13. Manager history stays top-five only. Other lower divisions, playoffs, domestic cups, Champions League, Europa League, Conference League and other competitions are excluded, as are incomplete or unresolved prices. Counts describe this archive, not a guarantee of every match ever played.</p><p>Older records use recorded Pinnacle closing prices. Recent archived prices use the last independently checked pre-match quote within 30 minutes of kick-off. The ledger labels each basis. Neither is a guarantee that a price was executable at your stake. Conflicting quotes are excluded. Where Pinnacle prices are missing, a reviewed bet365 prematch quote may be used. These fallbacks are explicitly labelled in the ledger, never described as Pinnacle closing prices.</p><p>{release.acquisitionComplete ? 'The current archive acquisition has finished.' : 'Recent-price acquisition is still running; coverage may expand after validation.'} The data check date is separate from the latest match date.</p></details>
 <details><summary>How do the odds ranges work?</summary><p>The odds range always refers to the named team’s win price, even when backing the draw or the opponent. Preset ranges include the lower bound and exclude the upper: 2.50 belongs to 2.50–3.00. Custom ranges include both bounds. Missing odds remain visible in the coverage count before role and odds filtering.</p></details>
 <details><summary>Why are double chance and Asian handicaps not included?</summary><p>They require their own recorded prices. Team −0.5 has the same settlement as a team win, but its quoted price can differ. Team +0.5 wins on a draw as well as a team win. We do not turn 1X2 odds into invented historical double-chance or handicap returns.</p><p><Link prefetch={false} href="/calculator/football">Use the double-chance and draw-no-bet calculator</Link> to estimate fair prices from a complete 1X2 market. These benchmarks are separate from the historical returns here.</p></details>
 <details><summary>What can a high historical ROI tell me?</summary><p>It shows what happened in the selected matches. A small sample, a few large winners or missing prices can dominate the result. Comparing many clubs and filters also makes chance standouts more likely. Use the full ledger, sample size and drawdown alongside ROI; historical leaders are not forecasts or published picks.</p></details>
 <p className="fa-filter-note"><Link href="/faq#return-atlas" prefetch={false}>Return Atlas questions &amp; worked examples →</Link></p><p className="fa-filter-note">The archive check date and latest included match date are shown above. Updates are published after validation; this is not a live odds feed.</p></section><RelatedLinks title="Keep researching the fixture." links={[
  { href: "/football-atlas/fixtures", title: "Matchday", description: "Best odds, win chances and past meetings for the next matches." },
  { href: "/manager-atlas", title: "Manager Return Atlas", description: "Follow managers across clubs and compare their head to head records." },
  { href: "/calculator/football", title: "Football fair odds", description: "Explore double chance and draw no bet prices." },
  { href: "/player-props", title: "Football tips & results", description: "Published player selections by competition." },
]} /></main><Footer /></div>;
}
