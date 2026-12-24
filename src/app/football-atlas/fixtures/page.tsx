import "@/app/research-mobile.css";
import ResearchToolNav from "@/components/ResearchToolNav";
import { researchTools } from "@/components/research-tools";
import frame from "@/components/ResearchPage.module.css";
import type { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import Footer from '@/components/Footer';
import { matchdayLab } from "@/lib/fixture-research";
import { readPenaltyDirectory } from "@/components/fair-odds-lab/lineup-penalty";
import { researchClubSlug } from "@/lib/football-research-links";
import type { MatchdayExtras } from "@/components/football-atlas/fixtures/extras";
import matchdayForm from "@/data/matchday-form.json";
import FixtureHistoryBoard from '@/components/football-atlas/fixtures/FixtureHistoryBoard';
import MatchdayIcon from '@/components/football-atlas/fixtures/MatchdayIcon';
import type { FixtureBoard as Board } from '@/components/football-atlas/fixtures/types';
import { applyReviewedFixtureCoaches } from '@/components/football-atlas/fixtures/reviewed-coaches';
import snapshot from '@/data/atlas-fixtures.json';
import { matchdayFaqs } from '@/data/matchday-faq';
import portraitCredits from '../../../../public/manager-atlas/portraits.json';
import './fixtures.css';

export const dynamic = 'force-static';
export const revalidate = 3600;
// Stable build timestamp for the static HTML and its first hydrated render.
const renderedAt = Date.now();
const url = 'https://ilmargine.bet/football-atlas/fixtures';
const title = 'Football Matchday: Best Odds, Chances and Head to Head';
const description = 'Every upcoming Premier League, Serie A, La Liga, Bundesliga and Ligue 1 match: best UK odds, win chances with the margin removed, past meetings and betting returns.';
export const metadata: Metadata = { title, description, alternates: { canonical: url }, robots: { index: true, follow: true }, openGraph: { title, description, url, type: 'website', images: [{ url: 'https://ilmargine.bet/football-atlas/matchday/share-v1.png', width: 1200, height: 630, alt: 'Return Atlas Matchday: upcoming football fixtures, manager H2H and club returns' }] }, twitter: { card: 'summary_large_image', title, description, images: ['https://ilmargine.bet/football-atlas/matchday/share-v1.png'] } };

async function matchdayExtras(board: Board): Promise<MatchdayExtras> {
  const [lab, directory] = await Promise.all([matchdayLab(board.fixtures), readPenaltyDirectory()]);
  const takers = new Map((directory ?? []).map(t => [t.clubSlug, t]));
  const penalties: MatchdayExtras['penalties'] = {};
  for (const f of board.fixtures) for (const club of [f.home, f.away]) {
    const taker = takers.get(researchClubSlug(f.league, club.name));
    if (taker?.ordered[0]) penalties[club.name] = { first: taker.ordered[0], second: taker.ordered[1] ?? null, href: taker.href };
  }
  // The small summaries are built from one board. After a data-only update they wait for the next build rather than mix.
  const form = matchdayForm.version === board.version ? matchdayForm.fixtures as MatchdayExtras['form'] : {};
  return { form, season: matchdayForm.season as MatchdayExtras['season'], penalties, lab };
}

export default async function FixturesPage() {
  const used = new Set(applyReviewedFixtureCoaches(snapshot as Board).fixtures.flatMap(f => [f.home.manager?.id, f.away.manager?.id]));
  const credits = Object.entries(portraitCredits).filter(([id]) => used.has(id));
  // Same tool record the shared header reads: its label and existing mark.
  const tool = researchTools.find(item => item.id === 'matchday')!;
  return <><main className={`atlas-fixtures ${frame.page}`}>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ '@context': 'https://schema.org', '@type': 'FAQPage', mainEntity: matchdayFaqs.map(({ question, answer }) => ({ '@type': 'Question', name: question, acceptedAnswer: { '@type': 'Answer', text: answer } })) }) }} />
    <div className="fm-shell">
      {/* Compact local header in the Tennis Matchday style. Same h1 and breadcrumb as before. */}
      <header className="fm-pagehead">
        <nav className="fm-crumbs" aria-label="Breadcrumb">
          <Link href="/" prefetch={false}>Home</Link><span aria-hidden="true">/</span>
          <Link href="/tools" prefetch={false}>Research tools</Link><span aria-hidden="true">/</span>
          <span aria-current="page">{tool.label}</span>
        </nav>
        <div className="fm-brand">
          <Image className="fm-brandmark" src={tool.image} alt="" width={36} height={36} priority unoptimized />
          <h1 className="fm-title">Football <span>Matchday</span></h1>
        </div>
        <p className="fm-lede">Best UK odds for every upcoming match, the win chance behind them, and what happened when these teams met before.</p>
        <p className="fm-scope">League matches only, since 2012/13: no cups, Europe or playoffs. Manager meetings count across all five leagues.</p>
      </header>
      <FixtureHistoryBoard board={snapshot as Board} renderedAt={renderedAt} extras={await matchdayExtras(snapshot as Board)} />
    </div>
    <ResearchToolNav current="matchday" />
    <div className="fm-shell">
      <section className="fm-guide fm-faq" aria-labelledby="matchday-faq-title"><h2 id="matchday-faq-title">Read the records.</h2>{matchdayFaqs.map(({ question, answer }) => <details key={question}><summary>{question}</summary><p>{answer}</p></details>)}</section>
      <p className="fm-final-note"><Link href="/fair-odds-lab/aerial">Explore lineup heights, aerial duels and delivery in Air Control ↗</Link></p>
      <section className="fm-guide" id="fixture-guide"><h2>Know what you’re looking at.</h2>
        <div className="fm-guide-grid">
          <div><span className="fm-guide-icon"><MatchdayIcon kind="histories" /></span><h3>One fixture. Two histories.</h3><p>Manager history follows these two coaches across clubs. Club history follows these two teams whoever was in charge. Shared meetings appear in both records, so the two returns are not independent evidence.</p></div>
          <div><span className="fm-guide-icon"><MatchdayIcon kind="outcomes" /></span><h3>Three past returns, always together.</h3><p>Open a match and choose Past meetings to see the past ROI of 1u on today’s home side, on the draw and on the away side, with the number of priced meetings behind them. Each team column follows that club or its current manager through previous meetings, at either venue and, for managers, across different clubs. Each return uses the actual recorded price. “W–D–W” is the separate count of wins, draws and wins.</p></div>
          <div><span className="fm-guide-icon"><MatchdayIcon kind="returns" /></span><h3>The numbers behind the colour.</h3><p>A green ROI figure marks positive past ROI from at least three priced meetings; negative returns stay neutral. In the meeting lists, mint and blue dots show which side won and grey shows a draw. Positive in both keeps fixtures where manager and club history are positive on the same outcome, with at least three priced meetings in each. Shared meetings are shown so you can see where the records overlap. These are browsing aids, not forecasts. A unit is a fixed stake: +2u from ten 1u bets is +20% ROI. Open a fixture, then show the club or manager meetings to see exactly which matches produced it.</p></div>
        </div>
        <details><summary>Where do the odds come from, and how fresh are they?</summary><p>We compare 11 UK bookmakers and show the best home, draw and away odds with the bookmaker that offers them. The bookmakers are read again every few hours when a match is days away, and more often as kick-off nears. Each opened match says when its odds were last read, and a match shows no odds once they are too old. Always check the odds with the bookmaker before you bet. 18+.</p></details>
        <details><summary>How is the win chance worked out?</summary><p>Bookmaker odds add up to more than 100% because of the margin. We remove that margin and show what is left as home, draw and away chances. It is the market’s view, not our prediction.</p></details>
        <details><summary>What history is covered?</summary><p>Verified results in the Premier League, Serie A, La Liga, Bundesliga and Ligue 1 from 2012/13 onwards. The optional Championship view adds regular-season club meetings, while manager records remain top-five only. Cups, playoffs, Europe, other lower divisions and unresolved matches remain excluded. A verified result without odds still counts as a meeting, but is excluded from ROI and market expectations. These are the meetings in our archive, not every meeting in a manager’s career. The full available archive is used consistently rather than selecting each pairing’s most profitable period.</p><p>Historical prices are closing or verified last prematch quotes as labelled in each match list. They are kept apart from the current odds in each row. Histories include only result dates before the snapshot date. Upcoming appointments are checked against current rosters and can change before kickoff. Schedule checks expire after seven days, when highlights and positive filters pause until the next refresh. This timer checks the schedule snapshot, not the age of the last league result. The archive coverage dates are shown separately above the fixtures.</p></details>
        <details><summary>What does “expected by the odds” mean?</summary><p>We convert all three recorded prices into probabilities and remove their combined margin. Adding those probabilities gives the number of wins or draws the historical market expected. It provides context alongside the actual count and ROI, without predicting the next match.</p></details>
        <details className="fm-photo-credits"><summary>Photo credits</summary><ul>{credits.map(([id, photo]) => <li key={id}><a href={photo.source} target="_blank" rel="noopener noreferrer">{photo.name}</a> · {photo.credit} · <a href={photo.licenseUrl} target="_blank" rel="noopener noreferrer">{photo.license}</a><small>{photo.changes}</small></li>)}</ul><p id="photo-rights">Some coach portraits are local identification thumbnails. Original rights remain with their respective rights holders.</p></details>
        <p className="fm-final-note">Odds and history only. Nothing here is a tip.</p>
      </section>
    </div>
  </main><Footer /></>;
}
