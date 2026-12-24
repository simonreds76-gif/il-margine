import { studioMetadata } from "@/lib/share-studio-metadata";
import RelatedLinks from "@/components/RelatedLinks";
import TennisMatchdayPromo from "@/components/TennisMatchdayPromo";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import frame from "@/components/ResearchPage.module.css";
import EditorialIcon from "@/components/EditorialIcon";
import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import ReturnAtlasClient from "@/components/return-atlas/ReturnAtlasClient";
import MatchdayPromo from "@/components/MatchdayPromo";
import challenger from "@/data/challenger-atlas-release.json";
import opening from "@/data/return-atlas-opening.json";
import release from "@/data/return-atlas-release.json";
import PlayerPageLinks from "@/components/return-atlas/PlayerPageLinks";
import AtlasTourLinks from "@/components/return-atlas/AtlasTourLinks";
import "./return-atlas.css";
import "./profit-chart.css";

export const dynamic = "force-static";
export const revalidate = false;

const title = "Return Atlas: ATP & Challenger Player ROI";
const description = "Explore historical ATP and Challenger player returns at recorded odds. Compare favourites and underdogs, betting on or against, by season, surface and odds range.";
const url = "https://ilmargine.bet/return-atlas";
export const metadata: Metadata = {
  title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
  ...studioMetadata("tennis-atlas"),
};

const date = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T12:00:00Z"));
const archiveMatches = Object.values(release.coverage).reduce((total, year) => total + year.archive_completed_main_draw_matches, 0);
const challengerTotal = Object.values(challenger.coverage).reduce((n,y)=>n+y.archive_completed_main_draw_matches,0);
const latestChallengerYear = Object.entries(challenger.coverage).at(-1)!;
const coveragePercent = (100 * release.matches / archiveMatches).toFixed(1);

export default function ReturnAtlasPage() {
  return <div className="min-h-screen bg-[#0f1117] text-slate-100">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({
      '@context': 'https://schema.org', '@type': 'WebApplication', '@id': `${url}#application`,
      name: 'Return Atlas Tennis', url, description, applicationCategory: 'SportsApplication',
      operatingSystem: 'Web', isAccessibleForFree: true,
      publisher: { '@type': 'Organization', name: 'Il Margine', url: 'https://ilmargine.bet' },
    }) }} />
    <main className={`return-atlas ${frame.page}`} data-look="ledger">
      <AtlasPageHeader edition="tennis" description="Compare player returns on the ATP Tour, the Challenger Tour or both. Explore each record by season, surface and odds.">
        <AtlasTourLinks current="men" />
        <details className={frame.help}><summary>How it works &amp; coverage</summary><p>Completed main-draw singles with odds for both players. One unit per match. Eligible results are completed men’s main-draw singles. Qualifiers, retirements and walkovers are excluded. ATP through {date(release.through)}. Challenger through {date(challenger.through)}.</p><p>Challenger odds cover {challenger.matches.toLocaleString("en-GB")} of {challengerTotal.toLocaleString("en-GB")} eligible results ({(100*challenger.matches/challengerTotal).toFixed(1)}%). In {latestChallengerYear[0]}, {latestChallengerYear[1].accepted.toLocaleString("en-GB")} of {latestChallengerYear[1].archive_completed_main_draw_matches.toLocaleString("en-GB")} have verified paired odds. Only priced matches enter the ROI.</p><p>Choose a player or explore the rankings. Open a record to inspect its matches and profit curve. For serve, return and head to head statistics, <Link href="/tennis-matchup" prefetch={false}>open Matchup Lab</Link>.</p><a href="#how-it-works">Read the full guide ↓</a></details>
      </AtlasPageHeader>
      <ReturnAtlasClient indexUrl={release.indexUrl} detailsBase={release.detailsBase} version={release.version} checkedAt={release.checkedAt} />
      <TennisMatchdayPromo />
      <MatchdayPromo compact />
      <PlayerPageLinks />
      <section className="atlas-about" aria-label="About Return Atlas">
        <p className="about-eyebrow">THE RECORD BEHIND THE RETURNS</p>
        <h2>Tennis betting history by tour</h2>
        <p className="about-intro">See how backing a player—or their opponent—would have performed at recorded odds. Compare seasons, surfaces and results as favourite or underdog across ATP and Challenger main-draw singles, including the Grand Slams in the ATP view.</p>
        <dl className="about-numbers">
          <div><dt>ATP matches with odds</dt><dd>{release.matches.toLocaleString("en-GB")}</dd></div>
          <div><dt>Challenger matches with odds</dt><dd>{challenger.matches.toLocaleString("en-GB")}</dd></div>
          <div><dt>Seasons covered</dt><dd>{release.years[0]}–{release.years.at(-1)}</dd></div>
        </dl>
        <div className="about-guide">
          <div><EditorialIcon name="compare" className="mb-3 h-10 w-10" /><h3>Bet on or bet against</h3><p>Back the named player, or back their opponent at the opponent’s recorded price. Each view shows its own profit and ROI.</p></div>
          <div><EditorialIcon name="markets" className="mb-3 h-10 w-10" /><h3>Favourite or underdog</h3><p>Split the record by the named player’s position in the market. The labels describe that player, whichever side you back.</p></div>
          <div><EditorialIcon name="bankroll" className="mb-3 h-10 w-10" /><h3>The same stake, every time</h3><p>Every match uses a hypothetical 1-unit stake. Wins and losses both count, so you can compare records on the same basis.</p></div>
        </div>
        <details><summary>Which ATP matches are included?</summary><p>The current release includes <strong>{release.matches.toLocaleString("en-GB")} of {archiveMatches.toLocaleString("en-GB")} eligible completed matches in our results archive ({coveragePercent}%)</strong>. Coverage runs from {release.years[0]} to {date(release.through)}; it is not a complete record of every ATP match or player’s career.</p><p>Only completed main-draw singles with a verified result and prices for both players are included. The ATP view excludes Challengers. Qualifying, ITF, team events, exhibitions, Olympics, retirements, walkovers and unresolved records are excluded. Missing matches can affect returns and rankings.</p><p>Archives were checked on {date(release.checkedAt)}. That is separate from the latest included match date.</p></details>
        <details><summary className="cursor-pointer py-3 font-semibold text-slate-200">How is player ROI calculated?</summary><p>ROI is net profit divided by total stakes, expressed as a percentage. At a flat stake of 1u, a win at 2.50 returns 1.50u profit and a loss costs 1u. The table includes both, using the recorded price for the side you select.</p></details>
        <details><summary className="cursor-pointer py-3 font-semibold text-slate-200">Is a high ROI skill or luck?</summary><p>Usually luck. Each record compares the player’s wins with the wins the odds implied once the bookmaker margin is removed. From 30 bets it also shows a variance range. A return inside that range is no stronger than variance alone would explain.</p></details>
        <details><summary className="cursor-pointer py-3 font-semibold text-slate-200">What does opening to last price show?</summary><p>Whether the player’s price shortened or drifted between the first odds and the last odds before the match, and what the same bets returned at each. We hold both prices for {opening.atp.matches.toLocaleString("en-GB")} ATP and {opening.challenger.matches.toLocaleString("en-GB")} Challenger matches since 2022.</p></details>
        <details><summary className="cursor-pointer py-3 font-semibold text-slate-200">What counts as a favourite or underdog?</summary><p>The favourite has the shorter of the two recorded prices; the underdog has the longer price. Equal prices appear in all matches but neither split. These labels always describe the named player, including when you choose to bet against them.</p></details>
        <details><summary className="cursor-pointer py-3 font-semibold text-slate-200">How do odds-range filters work?</summary><p>Choose a preset range or enter your own minimum and maximum decimal odds. The range always describes the named player, even when betting against them. Rankings, profit curves and match counts update for that selection. In each player’s record, compare the odds bands side by side and select one to see the matches behind it.</p><p>Preset bands include the starting price and stop before the next band: 2.50 belongs to 2.50–3.00. Custom ranges include both limits. The minimum-match filter applies after the odds, season, surface and player-role filters. A high historical ROI from a small sample is not evidence of a repeatable edge.</p></details>
        <details><summary className="cursor-pointer py-3 font-semibold text-slate-200">Are these Il Margine’s published tennis picks?</summary><p>No. This is a historical research tool showing what backing each player or opponent would have returned. Our <Link href="/tennis-tips" prefetch={false}>published tennis tips and results</Link> are tracked separately.</p></details>
        <p className="about-note">Historical returns describe what happened. They do not predict future profits.</p>
        <Link href="/return-atlas/credits" prefetch={false}>Data &amp; photo credits →</Link>
      </section>
      <RelatedLinks title="Explore the player behind the return." links={[
        { href: "/tennis-matchup", title: "Tennis Matchup Lab", description: "Compare playing profiles and previous meetings." },
        { href: "/tennis-tips", title: "Tennis tips & results", description: "Published selections and competition records." },
        { href: "/resources/tennis-retirement-rules", title: "Tennis retirement rules", description: "Check how bookmakers settle an unfinished match." },
        { href: "/faq#return-atlas", title: "Return Atlas explained", description: "Answers and worked examples for the archive.", icon: "guide" },
      ]} />
    </main>
    <Footer />
  </div>;
}
