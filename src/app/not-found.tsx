import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";

export default function NotFound() {
  return <div>
    <main id="main-content" className="site-container">
      <PageHeading title="Page not found" icon="method" crumb="Page not found">
        <p>This page has moved or no longer exists. Try one of these instead.</p>
      </PageHeading>
      <RelatedLinks title="Where to next" links={[
        { href: "/player-props", title: "Football tips", description: "Open player props and the latest results." },
        { href: "/tennis-tips", title: "Tennis tips", description: "Open tennis tips and the latest results." },
        { href: "/penalty-takers", title: "Penalty takers", description: "Who takes them at every club." },
        { href: "/tools", title: "Betting tools", description: "Match pages, returns and calculators." },
      ]} />
    </main>
    <Footer />
  </div>;
}
