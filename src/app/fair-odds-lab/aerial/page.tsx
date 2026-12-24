import '@/app/research-mobile.css';
import type { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import AirBoard from '@/components/air-control/AirBoard';
import AirGuide from '@/components/air-control/AirGuide';
import Footer from '@/components/Footer';
import RelatedLinks from '@/components/RelatedLinks';
import { researchTools } from '@/components/research-tools';
import frame from '@/components/ResearchPage.module.css';
import { airControlFaqs } from '@/data/air-control-faq';
import board from '@/data/atlas-fixtures.json';
import colours from '@/data/club-colours.json';
import { resolveTeamLogoPath } from '@/lib/team-logos';
import '../../football-atlas/fixtures/fixtures.css';
import './air-control.css';

// The shell never changes between releases. The matches are one public file the browser reads, so visits cost no server work.
export const dynamic = 'force-static';
const url = 'https://ilmargine.bet/fair-odds-lab/aerial';
const title = 'Air Control: Headed Shot Chances, Player Heights and Aerial Duels';
const description = 'Who is most likely to head a shot in every Premier League, Serie A, La Liga, Bundesliga and Ligue 1 match, with header maps, player heights, aerial duels and crosses.';
export const metadata: Metadata = { title, description, alternates: { canonical: '/fair-odds-lab/aerial' }, openGraph: { title, description, url, type: 'website' } };

/** Badge for every club we have a colour for, so the browser does not load the whole badge list. */
function clubCrests() {
  const known = new Map((board.fixtures as { home: { name: string; crest: string | null }; away: { name: string; crest: string | null } }[]).flatMap(f => [f.home, f.away]).map(c => [c.name, c.crest]));
  return Object.fromEntries(Object.keys(colours).flatMap(name => { const src = known.get(name) ?? resolveTeamLogoPath(name, 'all'); return src ? [[name, src]] : []; }));
}

export default function AirControlPage() {
  const tool = researchTools.find(item => item.id === 'aerial')!;
  return <><main className={`atlas-fixtures air-control ${frame.page}`}>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ '@context': 'https://schema.org', '@type': 'FAQPage', mainEntity: airControlFaqs.map(({ question, answer }) => ({ '@type': 'Question', name: question, acceptedAnswer: { '@type': 'Answer', text: answer } })) }) }} />
    <div className="fm-shell">
      <header className="fm-pagehead">
        <nav className="fm-crumbs" aria-label="Breadcrumb"><Link href="/" prefetch={false}>Home</Link><span aria-hidden="true">/</span><Link href="/tools" prefetch={false}>Research tools</Link><span aria-hidden="true">/</span><span aria-current="page">{tool.label}</span></nav>
        <div className="fm-brand"><Image className="fm-brandmark" src={tool.image} alt="" width={36} height={36} priority unoptimized /><h1 className="fm-title">Air <span>Control</span></h1></div>
        <p className="fm-lede">Who is most likely to head a shot in every upcoming match, and why: height, aerial duels, crosses and what the opponent allows.</p>
      </header>
      <AirBoard crests={clubCrests()} />
      <AirGuide />
      <section className="fm-faq" aria-labelledby="air-faq-title"><h2 id="air-faq-title">Questions</h2>
        {airControlFaqs.map(({ question, answer }) => <details key={question}><summary>{question}</summary><p>{answer}</p></details>)}</section>
      <RelatedLinks title="Dig deeper into a match" links={[
        { href: '/football-atlas/fixtures', title: 'Football Matchday', description: 'Best UK odds, chances and past meetings.' },
        { href: '/fair-odds-lab', title: 'Fair Odds Lab', description: 'Line-ups and fair goalscorer odds.' },
        { href: '/football-atlas', title: 'Club returns', description: 'What backing each club made since 2012/13.' },
        { href: '/penalty-takers', title: 'Penalty takers', description: 'Who takes them at every club.' },
      ]} />
    </div>
  </main><Footer /></>;
}
