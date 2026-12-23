import type { Metadata } from "next";
import Link from "next/link";
import ResourceArticlePage from "@/components/ResourceArticlePage";
import RetirementRuleIcon from "@/components/RetirementRuleIcon";
import BookmakerMark from "@/components/bookmakers/BookmakerMark";
import EditorialIcon from "@/components/EditorialIcon";
import ToolEmblem from "@/components/ToolEmblem";
import { BASE_URL } from "@/lib/config";
import { RETIREMENT_FAMILIES, RETIREMENT_PUBLISHED_DATE, RETIREMENT_REVIEW_DATE, TENNIS_RETIREMENT_RULES, retirementAnswer } from "@/lib/tennis-retirement-rules";
import "./retirement.css";

export const dynamic = "force-static";
const path = "/resources/tennis-retirement-rules";
const title = `Tennis Retirement Rules: ${TENNIS_RETIREMENT_RULES.length} UK Bookmakers Compared`;
const description = "Most UK bookmakers refund tennis match bets if a player retires. Ladbrokes and Coral pay out after one set, and Unibet pays the player who advances.";
export const metadata: Metadata = {
  title: { absolute: `${title} | Il Margine` }, description,
  alternates: { canonical: `${BASE_URL}${path}` }, robots: { index: true, follow: true },
  openGraph: { type: "article", title, description, url: `${BASE_URL}${path}`, siteName: "Il Margine", publishedTime: RETIREMENT_PUBLISHED_DATE, modifiedTime: RETIREMENT_REVIEW_DATE, images: [{ url: `${BASE_URL}/brand/20260913/social.png`, width: 1200, height: 630, alt: "Il Margine betting research and guides" }] },
  twitter: { card: "summary_large_image", title, description, images: [`${BASE_URL}/brand/20260913/social.png`] },
};
const longDate = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));
const recent = TENNIS_RETIREMENT_RULES.filter(rule => rule.checked === RETIREMENT_REVIEW_DATE).length;
const refunds = TENNIS_RETIREMENT_RULES.filter(rule => rule.family === "match").length;
const faq = [
  { q: "Is a tennis bet void if a player retires?", a: `At most UK bookmakers, yes. ${refunds} of the ${TENNIS_RETIREMENT_RULES.length} in our table refund match winner bets unless the match is finished. The others pay the player who advances, most of them only once the first set is finished.` },
  { q: "Does my player need to win a set for the bet to count?", a: "No. A first set rule only needs the set to be finished, whoever wins it. A retirement at 5-4 is still inside the first set. A retirement at 6-4, 0-0 comes after it." },
  { q: "What happens if my player is winning when they retire?", a: "Being ahead does not help. Your bet loses or is refunded, depending on the bookmaker. The opponent goes through even if they were behind." },
  { q: "What is the difference between a retirement and a walkover?", a: "A retirement happens after play starts. A walkover happens before the match starts, and a match winner bet is then normally refunded. Tournament winner bets have their own rules." },
  { q: "Are Challenger and ITF retirement rules the same as ATP rules?", a: "Not always. Sky Bet, Paddy Power and Betfair Sportsbook refund every match bet on ITF, UTR and exhibition matches after a retirement. BetMGM UK goes the other way: on ITF events it pays the player who advances once a set is finished." },
  { q: "Does bet365 pay if my opponent retires?", a: "Not in cash under its standard rule, which refunds the bet. A separate promotion can award Bet Credits on singles placed before play on ATP, WTA and Grand Slam matches. If your own player retires, the bet is refunded." },
  { q: "Do these rules apply to bets placed during the match?", a: "Often, but check. bet365, BetVictor, 10bet and QuinnBet say so in their rules. The bet365 promotion only covers bets placed before play." },
  { q: "Is a disqualification the same as a retirement?", a: "Not everywhere. bet365, Betfred, Betway and BetVictor refund a retirement but pay the player awarded the match after a disqualification. William Hill refunds both." },
  { q: "What are the 888sport and Betfair Exchange rules?", a: "We have not listed them because we could not confirm either from a current official UK page. The Betfair Sportsbook rule in our table does not apply to the Exchange. Check the rules shown with your market before you bet." },
];

export default function TennisRetirementRulesPage() {
  return <ResourceArticlePage eyebrow="Tennis betting rules · UK" title="Tennis retirement rules by bookmaker" description="A player retires mid-match. Is your bet paid, lost or refunded? It depends on the bookmaker, so here is each one’s rule in a single table." canonicalPath={path} datePublished={RETIREMENT_PUBLISHED_DATE} dateModified={RETIREMENT_REVIEW_DATE} takeaway={`${refunds} of these ${TENNIS_RETIREMENT_RULES.length} UK bookmakers refund your match bet if either player retires. Ladbrokes and Coral settle it once the first set is finished. Sky Bet, Paddy Power and Betfair Sportsbook do the same, but refund you if your own player retires. Unibet pays whoever advances.`} toc={[{ id: "bookmaker-rules", label: "The table" }, { id: "each-bookmaker", label: "Each bookmaker" }, { id: "example", label: "A £20 example" }, { id: "other-bets", label: "Sets, games, handicaps" }, { id: "questions", label: "Common questions" }]}>
    <section className="guide-section" id="bookmaker-rules"><div className="guide-section-heading"><EditorialIcon name="compare" /><h2>What happens to your bet if a player retires</h2></div>
      <p>This is for normal match winner bets on ATP, WTA and Grand Slam matches. “Refund” means you get your stake back. Tap a bookmaker for its exceptions.</p>
      <div className="guide-table-wrap retirement-table"><table>
        <caption>Match winner bets when a player retires</caption>
        <thead>
          <tr><th scope="col" rowSpan={2}>Bookmaker</th><th scope="colgroup" colSpan={2}>In the first set</th><th scope="colgroup" colSpan={2}>After the first set</th></tr>
          <tr><th scope="col">Your player retires</th><th scope="col">Opponent retires</th><th scope="col">Your player retires</th><th scope="col">Opponent retires</th></tr>
        </thead>
        <tbody>{TENNIS_RETIREMENT_RULES.map(rule => {
          const { early, late } = RETIREMENT_FAMILIES[rule.family];
          return <tr key={rule.slug}><th scope="row"><a href={`#${rule.slug}`}>{rule.name}</a></th>{[early.own, early.opponent, late.own, late.opponent].map((result, index) => <td key={index} className={`retirement-${result.toLowerCase()}`}>{result}</td>)}</tr>;
        })}</tbody>
      </table></div>
      <p className="retirement-coverage">We read {recent} of these rulebooks again on {longDate(RETIREMENT_REVIEW_DATE)}. The other {TENNIS_RETIREMENT_RULES.length - recent} were last checked on {longDate(RETIREMENT_PUBLISHED_DATE)}. Each entry below shows its own date. Betting shops and non-UK versions of these sites can have different rules.</p>
    </section>
    <section className="guide-section" id="each-bookmaker"><div className="guide-section-heading"><EditorialIcon name="guide" /><h2>The rule at each bookmaker</h2></div>
      <div className="retirement-list">{TENNIS_RETIREMENT_RULES.map(rule => <section key={rule.slug} id={rule.slug} className="retirement-entry">
        <header><BookmakerMark name={rule.name} /><div><h3>{rule.name} tennis retirement rules</h3><p className="retirement-family"><RetirementRuleIcon family={rule.family} />{RETIREMENT_FAMILIES[rule.family].label}</p></div></header>
        <p><strong>{retirementAnswer(rule)}</strong></p>
        <p>{rule.note}</p>
        {rule.other ? <p>{rule.other}</p> : null}
        <p className="retirement-sources"><a href={rule.source} target="_blank" rel="noopener noreferrer">{rule.sourceLabel ?? "Official tennis rules"} ↗</a>{rule.extraSource ? <a href={rule.extraSource} target="_blank" rel="noopener noreferrer">{rule.extraSourceLabel} ↗</a> : null}<span>Checked <time dateTime={rule.checked}>{longDate(rule.checked)}</time></span></p>
      </section>)}</div>
    </section>
    <section className="guide-section" id="example"><div className="guide-section-heading"><EditorialIcon name="bankroll" /><h2>Same £20 bet, different return</h2></div><p>You back Player A at 2.50. The first set finishes 6-4, then a player retires in the second. These returns include your £20 stake.</p><div className="retirement-example-grid">
      <div><h3>Your player retires</h3><dl><div><dt>Match must finish</dt><dd>£20 refund</dd></div><div><dt>First set must finish</dt><dd>£0</dd></div><div><dt>First set, then a refund</dt><dd>£20 refund</dd></div><div><dt>Player who advances</dt><dd>£0</dd></div></dl></div>
      <div><h3>The opponent retires</h3><dl><div><dt>Match must finish</dt><dd>£20 refund</dd></div><div><dt>First set must finish</dt><dd>£50 return</dd></div><div><dt>First set, then a refund</dt><dd>£50 return</dd></div><div><dt>Player who advances</dt><dd>£50 return</dd></div></dl></div>
    </div><p>So the best price is not always the best bet. If a player looks injured, the retirement rule can matter more than a small gap in the odds.</p><div className="guide-actions"><Link href="/bookmakers"><ToolEmblem name="margin" className="tool-emblem--compact" />Compare bookmaker margins ↗</Link><Link href="/tennis-tips"><ToolEmblem name="tennis" className="tool-emblem--compact" />See our tennis picks ↗</Link></div></section>
    <section className="guide-section" id="other-bets"><div className="guide-section-heading"><EditorialIcon name="method" /><h2>Set betting, total games and handicaps</h2></div><p>These tennis bets follow a different rule from the match winner. Most bookmakers refund them after a retirement, unless the result was already certain when play stopped.</p><p>For example, a match stops at 6-4 4-4. Eighteen games have been played, and the second set needs at least two more. Over 19.5 games has already won, because the match could not have finished with fewer than 20. Over 22.5 games was still open, so it is refunded.</p><p>Set betting, such as 2-0 or 2-1, normally needs the whole match to be finished. Rules can change, so check the terms shown with your bet.</p></section>
    <section className="guide-section" id="questions"><div className="guide-section-heading"><EditorialIcon name="about" /><h2>Tennis retirement betting questions</h2></div><div className="retirement-faq">{faq.map(item => <details key={item.q}><summary>{item.q}<span aria-hidden="true">+</span></summary><p>{item.a}</p></details>)}</div></section>
  </ResourceArticlePage>;
}
