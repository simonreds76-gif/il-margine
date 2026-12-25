import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import { pageMetadata } from "@/lib/page-metadata";

export const metadata = pageMetadata({
  path: "/track-record",
  title: "Betting Track Record: ROI, Yield and Results | Il Margine",
  description: "Our football player prop and tennis tips since October 2024: yield, strike rate, drawdown, variance and results by month and competition. Losing bets included.",
});

export default function TrackRecordLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <>
      <BreadcrumbSchema crumbs={[
        { name: "Home", url: "/" },
        { name: "Track Record", url: "/track-record" },
      ]} />
      {children}
    </>
  );
}
