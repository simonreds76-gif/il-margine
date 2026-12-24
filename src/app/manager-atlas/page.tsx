import type { Metadata } from "next";
import Link from "next/link";
import AtlasPageHeader from "@/components/AtlasPageHeader";
import Footer from "@/components/Footer";
import RelatedLinks from "@/components/RelatedLinks";
import frame from "@/components/ResearchPage.module.css";
import about from "@/components/football-atlas/ClubReturns.module.css";
import release from "@/data/manager-atlas-release.json";
import { MANAGER_ATLAS_FAQS } from "@/lib/manager-atlas-faq";
import { studioMetadata } from "@/lib/share-studio-metadata";
import portraits from "../../../public/manager-atlas/portraits.json";
import ManagerClient from "./ManagerClient";
import "@/app/football-atlas/football-atlas.css";
import "@/app/football-atlas/football-atlas-consistency.css";

export const dynamic = "force-static";
export const revalidate = false;
const url = "https://ilmargine.bet/manager-atlas";
const title = "Football Manager Betting Returns and Head to Head";
const description = "What a level bet on every manager's team would have returned since 2012: ROI, wins against the odds, whether variance explains it, and every head to head.";
export const metadata: Metadata = {
  title, description, alternates: { canonical: url }, robots: { index: true, follow: true, "max-image-preview": "large" },
  ...studioMetadata("manager"),
};
const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));

export default function ManagerAtlasPage() {
  const schema = [{ "@context": "https://schema.org", "@type": "WebApplication", name: "Return Atlas Managers", url, description, applicationCategory: "SportsApplication", operatingSystem: "Any", isAccessibleForFree: true }, { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: MANAGER_ATLAS_FAQS.map(({ question, answer }) => ({ "@type": "Question", name: question, acceptedAnswer: { "@type": "Answer", text: answer } })) }];
  return <div className="min-h-screen bg-[#0f1117] text-slate-100"><main className={`football-atlas ${frame.page}`}>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <AtlasPageHeader edition="managers" description="What 1u on every match would have returned, manager by manager, at every club he has had." />
    <ManagerClient indexUrl={release.indexUrl} />
    <noscript><p>The table needs JavaScript. The notes below work without it.</p></noscript>
    <section className={about.about} id="manager-faq">
      <h2>How manager returns work</h2>
      <p>{release.matches.toLocaleString("en-GB")} league matches from the Premier League, La Liga, Serie A, Bundesliga and Ligue 1, {day(release.fromDate)} to {day(release.through)}, under {release.managers} managers. Each bet risks 1u at the recorded odds. Past results, not a forecast. 18+</p>
      {MANAGER_ATLAS_FAQS.map(({ question, answer }) => <details key={question}><summary>{question}</summary><p>{answer}</p></details>)}
      <details><summary>Photo credits</summary><ul className={about.credits}>{Object.entries(portraits).map(([id, photo]) => <li key={id}><a href={photo.source} rel="nofollow">{photo.name}</a>: {photo.credit}, <a href={photo.licenseUrl} rel="nofollow">{photo.license}</a>. {photo.changes}</li>)}</ul></details>
      <p><Link href="/faq#return-atlas" prefetch={false}>More questions and worked examples</Link></p>
    </section>
    <RelatedLinks title="Keep researching the fixture." links={[
      { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Coming matches with past meetings and records." },
      { href: "/football-atlas", title: "Club returns", description: "The same table for every club." },
      { href: "/calculator/football", title: "Football fair odds", description: "Explore double chance and draw no bet prices." },
      { href: "/player-props", title: "Football tips & results", description: "Published player selections by competition." },
    ]} />
  </main><Footer /></div>;
}
