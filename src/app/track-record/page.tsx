import Link from "next/link";
import FaqAnswer from "@/components/FaqAnswer";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import { BASELINE_STATS } from "@/lib/baseline";
import { fullRecord, listedRecord, marketRecord } from "@/lib/listed-record.mjs";
import { questionSlug } from "@/lib/parse-faq";
import { fetchListedBets, fetchMonthlyPayload } from "@/lib/public-record";
import { RECORD_QUESTIONS } from "@/lib/record-questions.mjs";
import RecordCurve from "./RecordCurve";
import styles from "./record.module.css";

// Settling a bet in the admin refreshes this page; the long fallback limits Vercel work.
export const revalidate = 86400;

const count = (value: number) => value.toLocaleString("en-GB");
const units = (value: number) => `${value > 0 ? "+" : ""}${value.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}u`;
const staked = (value: number) => `${value.toLocaleString("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}u`;
const percent = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;
const month = (value: string) => new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}-15T12:00:00Z`));
const longMonth = (date: string) => new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${date}T12:00:00Z`));
const tone = (value: number) => value > 0 ? "up" : value < 0 ? "down" : undefined;
// The bets before the site had its own list. They are carried forward as totals.
const EARLIER = { from: "2024-10-01", to: "2026-01-31", profit: BASELINE_STATS.overall.total_profit };

export default async function TrackRecordPage() {
  const [bets, monthly] = await Promise.all([fetchListedBets(), fetchMonthlyPayload("combined").catch(() => null)]);
  const listed = bets && listedRecord(bets), earlier = BASELINE_STATS.overall, all = fullRecord(listed, earlier);
  const sports = bets ? [
    { name: "Football player props", href: "/player-props#picks", ...fullRecord(marketRecord(bets, "props"), BASELINE_STATS.props) },
    { name: "Tennis", href: "/tennis-tips#picks", ...fullRecord(marketRecord(bets, "tennis"), BASELINE_STATS.tennis) },
  ] : [];
  const months = listed && monthly?.show ? monthly.rows : [], tallest = Math.max(1, ...months.map(row => Math.abs(row.total_profit)));
  const winning = months.filter(row => row.total_profit > 0).length;
  const schema = { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: RECORD_QUESTIONS.flatMap(group => group.items).map(item => ({
    "@type": "Question", name: item.q, acceptedAnswer: { "@type": "Answer", text: item.a.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1") } })) };

  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <main id="main-content" className="site-container">
      <PageHeading title="Track record" icon="record"><p>What our football and tennis tips have made and lost, in units. Losing bets stay on the record.</p></PageHeading>

      {listed ? <>
        <div className={styles.top}>
          <section className={styles.panel} aria-labelledby="full-record">
            <h2 id="full-record">Full record</h2>
            <p className={styles.since}>Football and tennis, October 2024 to {longMonth(listed.to)}</p>
            <div className={styles.lead}><strong data-tone={tone(all.roi)}>{percent(all.roi)}</strong><p>ROI, also called yield<br /><b>{units(all.profit)}</b> from {staked(all.staked)} staked on {count(all.bets)} settled bets</p></div>
            <RecordCurve days={listed.curve} drawdown={listed.drawdown} earlier={EARLIER} />
          </section>

          <section className={`${styles.panel} ${styles.side}`} aria-labelledby="sports">
            <h2 id="sports">By sport</h2>
            <div className={styles.sports}>{sports.map(sport => <article key={sport.name}>
              <h3>{sport.name}</h3>
              <strong data-tone={tone(sport.roi)}>{percent(sport.roi)}</strong>
              <p>{units(sport.profit)} from {count(sport.bets)} bets</p>
              <p>Strike rate {sport.winRate.toFixed(1)}%</p>
              <Link href={sport.href} prefetch={false}>{sport.name === "Tennis" ? "See the tennis bets" : "See the football bets"}</Link>
            </article>)}</div>
          </section>
        </div>

        <dl className={styles.figures}>
          <div><dt>Strike rate</dt><dd>{all.winRate.toFixed(1)}%</dd><dd>Full record</dd></div>
          {months.length > 0 && <div><dt>Months in profit</dt><dd>{winning} of {months.length}</dd><dd>Since February 2026</dd></div>}
          <div><dt>Biggest drawdown</dt><dd>{listed.drawdown.units.toFixed(1)}u</dd><dd>Since February 2026</dd></div>
          <div><dt>Longest losing run</dt><dd>{listed.losingRun} bets</dd><dd>Since February 2026</dd></div>
        </dl>

        {months.length > 0 && <section id="monthly" className={styles.section} aria-labelledby="months">
          <h2 id="months">Month by month</h2>
          <p>Football and tennis together.</p>
          <div className={styles.tableBox}><table>
            <thead><tr><th scope="col">Month</th><th scope="col" className={styles.barHead}><span className="sr-only">Profit bar</span></th><th scope="col">Bets</th><th scope="col" className={styles.wide}>Staked</th><th scope="col">P/L</th><th scope="col">ROI</th></tr></thead>
            <tbody>{months.map(row => <tr key={row.month}><th scope="row">{month(row.month)}</th>
              <td className={styles.barCell} aria-hidden="true"><i data-tone={tone(row.total_profit)} style={{ width: `${Math.abs(row.total_profit) / tallest * 100}%` }} /></td>
              <td>{count(row.total_bets)}</td><td className={styles.wide}>{staked(row.total_stake)}</td><td data-tone={tone(row.total_profit)}>{units(row.total_profit)}</td><td data-tone={tone(row.roi)}>{percent(row.roi)}</td></tr>)}
              <tr className={styles.period}><th scope="row" colSpan={2}>Oct 2024 to Jan 2026</th><td>{count(earlier.total_bets)}</td><td className={styles.wide}>{staked(earlier.total_stake)}</td><td data-tone="up">{units(earlier.total_profit)}</td><td data-tone="up">{percent(earlier.total_profit / earlier.total_stake * 100)}</td></tr></tbody>
            <tfoot><tr><th scope="row" colSpan={2}>Full record</th><td>{count(all.bets)}</td><td className={styles.wide}>{staked(all.staked)}</td><td data-tone={tone(all.profit)}>{units(all.profit)}</td><td data-tone={tone(all.roi)}>{percent(all.roi)}</td></tr></tfoot>
          </table></div>
        </section>}
      </> : <section className={styles.panel}><p className={styles.since} role="status">The record cannot be loaded right now. Please try again in a few minutes.</p></section>}

      <section id="record-method" className={`${styles.section} ${styles.method}`} aria-labelledby="method">
        <h2 id="method">How we keep the record</h2>
        <ul>
          <li><strong>One price.</strong> The odds and bookmaker named when the tip went up.</li>
          <li><strong>One result.</strong> Won, lost or void. A void bet returns the stake and counts for nothing.</li>
          <li><strong>Units, not pounds.</strong> P/L is profit or loss in units. ROI is P/L ÷ units staked.</li>
          <li><strong>Settled bets only.</strong> Open bets join the record once they have a result.</li>
        </ul>
        <p className={styles.note}>From October 2024 to January 2026 the bets went out on our old Telegram channel. It was deleted, so that period is carried forward as totals: every stake counts as 1 unit, and some detail, such as win counts and the split by competition, is an estimate. Every bet since 4 February 2026 is listed on the tips pages.</p>
      </section>

      <section className={styles.section} aria-labelledby="questions">
        <h2 id="questions">Questions about the record</h2>
        <div className={styles.questions}>{RECORD_QUESTIONS.map(group => <div key={group.title}>
          <h3>{group.title}</h3>
          <div>{group.items.map(item => <details key={item.q} id={questionSlug(item.q)}><summary><h4>{item.q}</h4></summary><div className={styles.answer}><FaqAnswer text={item.a} /></div></details>)}</div>
        </div>)}</div>
      </section>

      <RelatedLinks title="Check it yourself" links={[
        { href: "/resources/how-to-read-a-tipster-track-record", title: "How to check a tipster", description: "Use it on us too." },
        { href: "/calculator/returns", title: "Returns calculator", description: "The same bets with your own unit and bank." },
        { href: "/the-edge", title: "How we work", description: "How a bet gets picked, tool by tool." },
        { href: "/faq", title: "Betting questions, answered", description: "Odds, bet types and rules in short answers." },
      ]} />
      <p className={styles.legal}>Past results do not tell you what the next bets will do. 18+</p>
    </main><Footer /></div>;
}
