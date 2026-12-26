import type { Metadata } from "next";
import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import release from "@/data/return-atlas-release.json";
import men from "@/data/atp-photo-credits.json";
import women from "@/data/wta-photo-credits.json";

export const dynamic = "force-static";
export const revalidate = false;
export const metadata: Metadata = {
  title: "Return Atlas data & photo credits",
  description: "Historical data and player photograph attribution for Il Margine’s Return Atlas.",
  alternates: { canonical: "https://ilmargine.bet/return-atlas/credits" },
};

type Credit = { name: string; author: string; source: string; licence: string; licenceUrl?: string };
const credits = Object.entries({ ...men.players, ...women.players } as Record<string, Credit>).sort((a, b) => a[1].name.localeCompare(b[1].name, "en-GB"));

export default function CreditsPage() {
  return <div className="min-h-screen bg-[#0f1117] text-slate-100"><main className="site-container">
    <PageHeading title="Data and photo credits" icon="players" trail={[{ href: "/return-atlas", label: "Return Atlas" }]}><p>Attribution for historical records and player photography.</p></PageHeading>
    <Link href="/return-atlas" prefetch={false} className="inline-flex min-h-11 items-center text-emerald-300">Back to player records</Link>
    <p className="max-w-4xl my-6 text-slate-300">Extended head to head records also use historical prices from <a href="https://www.tennisexplorer.com/" className="text-emerald-300">TennisExplorer</a>, including the <a href="https://www.kaggle.com/datasets/alimoh89/tennis-results-and-betting-odds-20142025" className="text-emerald-300">archive compiled by Ali Mohammadi</a>, <a href="https://www.tennis-data.co.uk/" className="text-emerald-300">Tennis Data</a>, <a href="https://tennisdata.app/downloads/" className="text-emerald-300">TennisData.app</a> and <a href="https://www.kaggle.com/datasets/ehallmar/a-large-tennis-dataset-for-atp-and-itf-betting" className="text-emerald-300">E. Hallmar’s historical moneyline archive</a>. Each priced meeting identifies its source and the bookmaker where supplied. TennisData.app does not identify the bookmaker or exact capture time. These are recorded historical prices, with opening snapshots labelled where applicable; they are not all verified closing prices. Results without a price remain visible in the meeting record and do not contribute to betting returns.</p>
    <p className="max-w-4xl my-6 text-slate-300">The 2021 extension uses Valuebetennis’s recorded Pinnacle opening prices under CC BY 4.0. Later seasons use recorded prices from before each match, including closing snapshots where available. The match ledger identifies opening prices separately.</p>
    <p className="max-w-4xl my-6 text-slate-300">The <Link href="/return-atlas/wta" prefetch={false} className="text-emerald-300">women’s pages</Link> use Pinnacle opening and closing prices from <a href="https://www.valuebetennis.com/en/donnees.htm" className="text-emerald-300">Valuebetennis</a> under <a href="https://creativecommons.org/licenses/by/4.0/" className="text-emerald-300">CC BY 4.0</a>, and Bet365 and Pinnacle prices from <a href="https://www.tennis-data.co.uk/" className="text-emerald-300">Tennis-Data</a>, which carry no clock time. We matched each price to one finished result, left out anything unclear, and worked out the flat-stake returns shown. These sums are Il Margine’s and are not endorsed by either source.</p>
    <article className="max-w-4xl space-y-6 text-slate-300 [&_h2]:mb-3 [&_h2]:mt-8 [&_h2]:text-xl [&_h2]:font-semibold [&_h2]:text-white [&_p]:mb-4 [&_p]:leading-7 [&_a]:text-emerald-300 [&_li]:border-t [&_li]:border-slate-800 [&_ul]:list-none" dangerouslySetInnerHTML={{ __html: release.creditsHtml }} />
    <details id="player-photos" className="max-w-4xl border-t border-slate-800 text-slate-300 [&_a]:text-emerald-300">
      <summary className="min-h-11 cursor-pointer py-3 font-semibold text-white">Player photos ({credits.length})</summary>
      <p className="mb-4 leading-7">From Wikimedia Commons, cropped to the player’s face and made smaller. Is one of these you, or is a name wrong? <Link href="/contact" prefetch={false}>Tell us</Link> and we will take it down or fix it.</p>
      <ul className="grid gap-x-8 sm:grid-cols-2">{credits.map(([id, photo]) => <li key={id} className="border-t border-slate-800 py-3 leading-6"><strong className="font-semibold text-white">{photo.name}</strong><br />{photo.author} · <a href={photo.source}>Original</a> · {photo.licenceUrl ? <a href={photo.licenceUrl}>{photo.licence}</a> : photo.licence}</li>)}</ul>
    </details>
  </main><Footer /></div>;
}
