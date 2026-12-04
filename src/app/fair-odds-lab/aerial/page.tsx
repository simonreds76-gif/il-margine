import RelatedLinks from "@/components/RelatedLinks";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import researchStyles from "@/components/ResearchPage.module.css";
import type {Metadata} from 'next';
import Footer from '@/components/Footer';
import AerialBoard from '@/components/aerial/AerialBoard';
import type {LabLink} from '@/components/aerial/types';
import clubs from '@/data/football-research-clubs.json';
import {researchClubSlug,researchNameKey} from '@/lib/football-research-links';
import {readLabBoard} from '@/lib/lab-board-artifact';
import {labFixtureHref} from '@/lib/lab-fixture-route';
import './aerial.css';

export const metadata:Metadata={title:'Air Control: Lineup Height, Headers & Delivery',description:'Compare football starting XIs in height, aerial duels and headed shots. Explore the players and the corners and crosses behind each matchup.',alternates:{canonical:'/fair-odds-lab/aerial'},openGraph:{title:'Air Control | Il Margine',description:'The height. The players. The delivery. Explore the aerial side of the next football fixtures.',url:'/fair-odds-lab/aerial'}};
// The page now joins the Lab's line-up board, which is refreshed every five minutes from the same public snapshot.
export const revalidate=300;
/** Every Lab fixture, on every date in the board, as a join key for Air Control's own calendar. No aerial figure is derived here. */
async function labLinks():Promise<LabLink[]> {
 const board=await readLabBoard();
 return board.fixtures.map(f=>({kickoff:f.kickoffUtc,href:labFixtureHref(f),status:f.lineupStatus,observedAt:f.lineupObservedAt,
  named:f.lineupStatus!=='pending'&&f.teams.every(t=>t.players.length===11),names:f.teams.map(t=>t.name),
  keys:f.teams.map(t=>{const slug=researchClubSlug(f.league,t.name);
   return [...new Set([t.name,...(clubs.find(c=>c.slug===slug)?.aliases??[])].map(researchNameKey))];})}));
}
const faqs=[
 ['What does Air Control show?','It brings together reported player heights, recent aerial duels, headed shots, corners and crosses for upcoming league fixtures. Start with the overall size difference, inspect the players, then check how often their teams supply the box.'],
 ['Are these the confirmed starting teams?','Expected XIs come first, with a clear label, and confirmed XIs replace them when available. We currently look for lineups for today and the next three days. The fixture list looks eight days ahead, so matches further away can appear without lineups. If a lineup becomes too old or kickoff passes, its comparison is hidden until it is suitable to show again.'],
 ['Why does a fixture have a line-up but no aerial comparison?','The line-up and the aerial figures are compiled separately. When a line-up is in but its heights and aerial records have not been compiled for that exact XI, the fixture is labelled “line-up in, aerial pending” and links to the line-ups and player research. We never estimate a height or an aerial figure to fill the gap.'],
 ['Does a taller team have a betting edge?','Height is one part of the picture. Technique, delivery, movement and the opposition matter too. These statistics help you investigate a match; they do not calculate fair odds or establish a profitable bet.'],
 ['Which matches contribute to the statistics?','The archive covers the five major domestic leagues in England, France, Germany, Italy and Spain, starting in 2025/26. Player statistics use up to ten covered appearances and team delivery uses up to five matches, all before the fixture you are viewing. Cups and other leagues are excluded.'],
];
export default async function AerialPage({searchParams}:{searchParams:Promise<Record<string,string|string[]|undefined>>}) {
 const params=process.env.NODE_ENV==='development'?await searchParams:{};
 const example=process.env.NODE_ENV==='development'&&params.example==='1';
 const url=example?'/fair-odds-lab/aerial-check.json':process.env.AERIAL_BOARD_URL||'https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/fair-odds-lab/aerial.json';
 return <><main className={`aerial-page ${researchStyles.page}`}><AtlasPageHeader edition="aerial" description="Height, headers and delivery. Compare the expected starting teams, explore who competes in the air and see how their teammates supply the box. Confirmed XIs replace the expected teams when available."/>
 <AerialBoard url={url} example={example} lab={example?[]:await labLinks()}/>
 <section className="aerial-faq"><p className="aerial-kicker">HOW TO USE IT</p><h2>From size to involvement.</h2>{faqs.map(([q,a])=><details key={q}><summary>{q}</summary><p>{a}</p></details>)}</section>
 <details className="aerial-method"><summary>Coverage and calculation notes</summary><p>Height panels use the available outfield heights, with coverage and missing players shown. The tallest-three average needs at least three known heights. Partial figures describe the known players, not the full XI; no height is estimated. The combined team comparison requires all ten outfield heights on both sides. Player details show when each reported height was checked.</p><p>Aerial duels show contests won out of attempts. Fewer than 20 contests, five appearances or 450 minutes is labelled limited data. Headed shots per 90 uses only matches with shot data and requires three appearances and 270 minutes. A player’s role describes their usual position, not a predicted marking assignment.</p><p>Expected lineups expire after 30 hours and confirmed lineups after two hours, or at kickoff if earlier. The calendar and board also have freshness limits. A failed update keeps the last published snapshot with its original timestamp. The page never collects provider data when you visit.</p><p>Player photos use exact player identities; an unavailable image displays a neutral player icon. This tool is independent of the teams, competitions and data providers shown.</p></details>
 <RelatedLinks title="Keep exploring" label="Related football tools" links={[
 {href:"/fair-odds-lab",title:"Fair Odds Lab",description:"Compare our goalscorer estimates with bookmaker prices.",icon:"lab"},
 {href:"/football-atlas/fixtures",title:"Matchday",description:"Upcoming fixtures with manager and club history.",icon:"matchday"},
 {href:"/football-atlas",title:"Football Return Atlas",description:"Club returns at the recorded odds.",icon:"football"},
 ]} />
 <script type="application/ld+json" dangerouslySetInnerHTML={{__html:JSON.stringify({'@context':'https://schema.org','@type':'FAQPage',mainEntity:faqs.map(([q,a])=>({'@type':'Question',name:q,acceptedAnswer:{'@type':'Answer',text:a}}))}).replace(/</g,'\\u003c')}}/>
 </main><Footer/></>;
}
