import { studioMetadata } from "@/lib/share-studio-metadata";
import RelatedLinks from "@/components/RelatedLinks";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import frame from "@/components/ResearchPage.module.css";
import type { Metadata } from "next";
import Footer from "@/components/Footer";
import { BASE_URL } from "@/lib/config";
import { MATCHUP_FAQS } from "@/lib/tennis-matchup-faq";
import release from "@/data/tennis-matchup-release.json";
import MatchupClient from "./MatchupClient";
import styles from "./Matchup.module.css";

export const dynamic="force-static";
const title="Tennis Head to Head: Stats, Odds and Returns Compared";
const description="Put two ATP players side by side: head to head, returns at recorded odds, serve and return stats, aces, surfaces and every meeting with the score.";
export const metadata: Metadata={title,description,alternates:{canonical:`${BASE_URL}/tennis-matchup`},robots:{index:true,follow:true},
  ...studioMetadata("tennis-matchup"),};
const readable=(date:string)=>new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"}).format(new Date(`${date}T12:00:00Z`));

export default function TennisMatchupPage(){
  const schema=[{"@context":"https://schema.org","@type":"WebApplication",name:"Tennis Matchup Lab",url:`${BASE_URL}/tennis-matchup`,description,applicationCategory:"SportsApplication",operatingSystem:"Any",isAccessibleForFree:true},
    {"@context":"https://schema.org","@type":"FAQPage",mainEntity:MATCHUP_FAQS.map(({question,answer})=>({"@type":"Question",name:question,acceptedAnswer:{"@type":"Answer",text:answer}}))},
    {"@context":"https://schema.org","@type":"BreadcrumbList",itemListElement:[{ "@type":"ListItem",position:1,name:"Home",item:BASE_URL},{"@type":"ListItem",position:2,name:"Betting tools",item:`${BASE_URL}/tools`},{"@type":"ListItem",position:3,name:"Tennis Matchup Lab",item:`${BASE_URL}/tennis-matchup`}]}];
  return <><main className={`${frame.page} ${styles.page}`}>
    <script type="application/ld+json" dangerouslySetInnerHTML={{__html:JSON.stringify(schema).replace(/</g,"\\u003c")}}/>
    <AtlasPageHeader edition="matchup" description="Two players side by side: head to head, returns at the odds, serve, return and surface." />
    <MatchupClient indexUrl={release.indexUrl}/>
    <noscript><p>Choosing players needs JavaScript. The notes below work without it.</p></noscript>
    <section className={styles.about} id="faq" aria-labelledby="matchup-faq-title"><h2 id="matchup-faq-title">How Matchup Lab works</h2>
      <p>{release.matches.toLocaleString("en-GB")} ATP main-draw matches with odds since 2021, checked {readable(release.checkedAt)}. Head to head adds older matches from {readable(release.historyFrom)}, at every level we have. Past results, not a forecast. 18+</p>
      {MATCHUP_FAQS.map(({question,answer})=><details key={question}><summary>{question}</summary><p>{answer}</p></details>)}</section>
    <RelatedLinks id="explore-tennis" title="More on both players." label="Related tennis research" links={[
      {href:"/return-atlas",title:"Tennis Return Atlas",description:"Player returns by season, surface and odds.",icon:"tennis"},
      {href:"/return-atlas/players",title:"Player betting records",description:"Every active player with 30+ ATP matches, A to Z.",icon:"tennis"},
      {href:"/tennis-matchday",title:"Tennis Matchday",description:"Today\u2019s matches with odds and past meetings.",icon:"tennis"},
      {href:"/resources/tennis-retirement-rules",title:"Tennis retirement rules",description:"Check when a bookmaker pays, loses or refunds a bet.",icon:"rules"},
    ]} />
  </main><Footer/></>;
}
