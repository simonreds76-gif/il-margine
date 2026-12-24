import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import ToolEmblem, { type ToolEmblemName } from "@/components/ToolEmblem";
import { BASE_URL } from "@/lib/config";
import { pageMetadata } from "@/lib/page-metadata";
import styles from "./contact.module.css";

export const dynamic = "force-static";
const title = "Contact Il Margine";
const description = "Report a wrong result or penalty taker, ask a question, or talk to us about working together. Email contact@ilmargine.bet or partners@ilmargine.bet.";
export const metadata = pageMetadata({ path: "/contact", title, description });

const mail = (to: string, subject: string, body = "") => `mailto:${to}@ilmargine.bet?subject=${encodeURIComponent(subject)}${body ? `&body=${encodeURIComponent(body)}` : ""}`;
const reasons: { icon: ToolEmblemName; title: string; text: string; action: string; href: string }[] = [
  { icon: "record", title: "Something is wrong", text: "A result, a penalty taker, a photo or a number that does not look right. The email opens with what we need already laid out.", action: "Report a mistake",
    href: mail("contact", "Something is wrong on the site", "Page link:\nMatch, club or player:\nWhat is wrong:\nWhere I saw the right answer (link):\n") },
  { icon: "faq", title: "Ask a question", text: "About a tip, a calculator, a page or anything you cannot find in the questions and answers.", action: "Ask us", href: mail("contact", "A question") },
  { icon: "contact", title: "Work with us", text: "Interviews, data, links to our research or a business idea. Tell us what it is and who it is for.", action: "Email partners", href: mail("partners", "Working together") },
];

export default function ContactPage() {
  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ "@context": "https://schema.org", "@type": "ContactPage", name: title, url: `${BASE_URL}/contact`, mainEntity: { "@type": "Organization", name: "Il Margine", url: BASE_URL, email: "contact@ilmargine.bet" } }) }} />
    <main className="site-container">
      <PageHeading title="Contact Il Margine" icon="contact"><p>Il Margine is run by one person, a former odds compiler. Email is the best way to reach him.</p></PageHeading>
      <div className={styles.cards}>{reasons.map(reason => <section key={reason.title} className={styles.card}><ToolEmblem name={reason.icon} className={styles.art} /><h2>{reason.title}</h2><p>{reason.text}</p><a className={styles.button} href={reason.href}>{reason.action}</a></section>)}</div>
      <div className={styles.other}>
        <section><h2>What helps us fix it</h2><table className={styles.table}><tbody>
          <tr><th scope="row">Wrong result</th><td>The match, the bet and a link to the right figure</td></tr>
          <tr><th scope="row">Wrong odds</th><td>The bookmaker, the bet, the date and the time</td></tr>
          <tr><th scope="row">Penalty taker</th><td>A press conference, match report or video, and its date</td></tr>
          <tr><th scope="row">Screenshots</th><td>Cover your account number, balance and name first</td></tr>
        </tbody></table></section>
        <section><h2>Your data</h2><p>To ask what we hold about you, or to have it deleted, <a href={mail("contact", "Privacy request")}>email us with “Privacy request”</a> as the subject. Do not send ID unless we ask.</p>
          <p>Email not opening? Write to <span className={styles.address}>contact@ilmargine.bet</span> or <span className={styles.address}>partners@ilmargine.bet</span>.</p></section>
      </div>
      <RelatedLinks title="You may not need to write" links={[
        { href: "/faq", title: "Betting questions, answered", description: "Odds, bet types, rules and how our pages work." },
        { href: "/track-record", title: "Track record", description: "Every settled tip and the ROI by month." },
      ]} />
    </main><Footer />
  </div>;
}
