import "@/app/research-mobile.css";
import RelatedLinks from "@/components/RelatedLinks";
import { researchTools } from "@/components/research-tools";
import frame from "@/components/ResearchPage.module.css";
import type { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import Footer from '@/components/Footer';
import { matchdayLab, playerFace } from "@/lib/fixture-research";
import { readPenaltyDirectory } from "@/components/fair-odds-lab/lineup-penalty";
import { researchClubSlug } from "@/lib/football-research-links";
import type { MatchdayExtras } from "@/components/football-atlas/fixtures/extras";
import matchdayForm from "@/data/matchday-form.json";
import FixtureHistoryBoard from '@/components/football-atlas/fixtures/FixtureHistoryBoard';
import MatchdayGuide from '@/components/football-atlas/fixtures/MatchdayGuide';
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
    if (!taker?.ordered[0]) continue;
    const person = (name: string) => ({ name, image: playerFace(name, club.name, f.league) });
    penalties[club.name] ??= { first: person(taker.ordered[0]), second: taker.ordered[1] ? person(taker.ordered[1]) : null, href: taker.href };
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
    <div className="fm-shell">
      <MatchdayGuide />
      <section className="fm-faq" aria-labelledby="matchday-faq-title"><h2 id="matchday-faq-title">Questions</h2>
        {matchdayFaqs.map(({ question, answer }) => <details key={question}><summary>{question}</summary><p>{answer}</p></details>)}
        <details className="fm-photo-credits"><summary>Photo credits</summary><ul>{credits.map(([id, photo]) => <li key={id}><a href={photo.source} target="_blank" rel="noopener noreferrer">{photo.name}</a> · {photo.credit} · <a href={photo.licenseUrl} target="_blank" rel="noopener noreferrer">{photo.license}</a><small>{photo.changes}</small></li>)}</ul><p id="photo-rights">Some coach portraits are local identification thumbnails. Original rights remain with their respective rights holders.</p></details>
      </section>
    <RelatedLinks title="Dig deeper into a match" links={[
      { href: '/football-atlas', title: 'Club returns', description: 'What backing each club made since 2012/13.' },
      { href: '/manager-atlas', title: 'Manager returns', description: 'The same for every manager, club by club.' },
      { href: '/fair-odds-lab', title: 'Fair Odds Lab', description: 'Line-ups and fair goalscorer odds.' },
      { href: '/penalty-takers', title: 'Penalty takers', description: 'Who takes them at every club.' },
    ]} /></div>
  </main><Footer /></>;
}
