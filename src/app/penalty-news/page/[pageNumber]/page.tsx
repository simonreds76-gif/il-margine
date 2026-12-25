import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PenaltyNewsFeed from "@/components/PenaltyNewsFeed";
import { penaltyNews } from "@/lib/penalty-news-data";
import { newsPagePath, NEWS_PAGE_SIZE } from "@/lib/penalty-news";

export const dynamic = "force-static";
export const dynamicParams = false;
const pageCount = Math.ceil(penaltyNews.articles.length / NEWS_PAGE_SIZE);
type Props = { params: Promise<{ pageNumber: string }> };
export function generateStaticParams() {
  return Array.from({ length: pageCount }, (_, i) => ({ pageNumber: String(i + 1) }));
}
function validPage(raw: string) {
  const page = Number(raw);
  return /^\d+$/.test(raw) && String(page) === raw && page >= 1 && page <= pageCount ? page : null;
}
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const page = validPage((await params).pageNumber);
  if (!page) return { title: "Archive not found", robots: { index: false } };
  return { title: `Penalty News archive, page ${page}`, description: "Earlier penalty reports from this season: who took it, scored or missed, and the match.", alternates: { canonical: `https://ilmargine.bet${newsPagePath(page)}` } };
}
export default async function PenaltyNewsArchive({ params }: Props) {
  const page = validPage((await params).pageNumber);
  if (!page) notFound();
  if (page === 1) permanentRedirect("/penalty-news");
  return <div><main id="main-content" className="site-container">
    <PageHeading title="Penalty News archive" crumb={`Page ${page}`} icon="penalty" parent={{ href: "/penalty-news", label: "Penalty News" }}><p>Earlier penalties from this season. The filters search every report, not only this page.</p></PageHeading>
    <PenaltyNewsFeed articles={penaltyNews.articles} page={page} /></main><Footer /></div>;
}
