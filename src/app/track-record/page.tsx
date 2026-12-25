import Link from "next/link";
import FaqAnswer from "@/components/FaqAnswer";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import { BASELINE_STATS, calculateROI } from "@/lib/baseline";
import { getDisplayBetCategoryLabel } from "@/lib/bet-category";
import { listedRecord, recordGroups, withEarlier, type RecordTotals } from "@/lib/listed-record.mjs";
import { questionSlug } from "@/lib/parse-faq";
import { fetchListedBets, fetchMonthlyPayload } from "@/lib/public-record";
import { RECORD_QUESTIONS } from "@/lib/record-questions.mjs";
import { rangeLabel } from "@/lib/variance-range.mjs";
import RecordCurve from "./RecordCurve";
import styles from "./record.module.css";

// Settling a bet in the admin refreshes this page; the long fallback limits Vercel work.
export const revalidate = 86400;

const count = (value: number) => value.toLocaleString("en-GB");
const units = (value: number) => `${value > 0 ? "+" : ""}${value.toLocaleString("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}u`;
const staked = (value: number) => `${value.toLocaleString("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}u`;
const percent = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;
const day = (date: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${date}T12:00:00Z`));
const month = (value: string) => new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}-15T12:00:00Z`));
const tone = (value: number) => value > 0 ? "up" : value < 0 ? "down" : undefined;
const TENNIS: Record<string, string> = { atp: "ATP Tour", challenger: "Challenger", ausopen: "Australian Open", rolandgarros: "Roland Garros", wimbledon: "Wimbledon", usopen: "US Open", other: "Other tennis" };
const competition = (market: string, category: string) => market === "tennis" ? TENNIS[category] ?? category : getDisplayBetCategoryLabel({ market, category });
const MARKETS: Record<string, { name: string; href: string; link: string }> = {
  props: { name: "Football player props", href: "/player-props#picks", link: "See the football bets" },
  tennis: { name: "Tennis", href: "/tennis-tips#picks", link: "See the tennis bets" },
};
const SMALL = 50;

function Cells({ row }: { row: RecordTotals }) {
  return <><td>{count(row.bets)}</td><td className={styles.wide}>{row.wins}-{row.losses}</td><td className={styles.wide}>{staked(row.staked)}</td>
    <td data-tone={tone(row.profit)}>{units(row.profit)}</td><td data-tone={tone(row.roi)}>{percent(row.roi)}</td></>;
}
const Heads = ({ first }: { first: string }) => <thead><tr><th scope="col">{first}</th><th scope="col">Bets</th><th scope="col" className={styles.wide}>W-L</th><th scope="col" className={styles.wide}>Staked</th><th scope="col">P/L</th><th scope="col">ROI</th></tr></thead>;

export default async function TrackRecordPage() {
  const [bets, monthly] = await Promise.all([fetchListedBets(), fetchMonthlyPayload("combined").catch(() => null)]);
  const record = bets && listedRecord(bets), groups = bets ? recordGroups(bets) : [];
  const { props, tennis, overall } = BASELINE_STATS, all = withEarlier(record, overall);
  const months = monthly?.show ? monthly.rows : [], tallest = Math.max(1, ...months.map(row => Math.abs(row.total_profit)));
  // The strip runs a little past the range or the result, whichever is further out.
  const span = record ? Math.max(record.range.high, Math.abs(record.roi)) * 1.25 : 1, at = (value: number) => `${(value + span) / (2 * span) * 100}%`;
  const schema = { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: RECORD_QUESTIONS.flatMap(group => group.items).map(item => ({
    "@type": "Question", name: item.q, acceptedAnswer: { "@type": "Answer", text: item.a.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1") } })) };

  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <main id="main-content" className="site-container">
      <PageHeading title="Track record" icon="record"><p>What our football and tennis tips have made and lost, in units. Losing bets stay on the record.</p></PageHeading>

      <div className={styles.top}>
        {record ? <section className={styles.panel} aria-labelledby="listed">
          <h2 id="listed">Listed bet by bet</h2>
          <p className={styles.since}>Since {day(record.from)}, each with its odds, stake and result.</p>
          <div className={styles.lead}><strong data-tone={tone(record.roi)}>{percent(record.roi)}</strong><p>ROI, also called yield<br /><b>{units(record.profit)}</b> from {staked(record.staked)} staked on {count(record.bets)} settled bets</p></div>
          <RecordCurve days={record.curve} drawdown={record.drawdown} />
        </section> : <section className={styles.panel}><h2>Listed bet by bet</h2><p className={styles.since} role="status">The listed bets cannot be loaded right now. Please try again in a few minutes.</p></section>}

        <section className={`${styles.panel} ${styles.whole}`} aria-labelledby="whole">
          <h2 id="whole">Since October 2024</h2>
          <p className={styles.since}>The listed bets plus an earlier period we only kept as totals.</p>
          <table className={styles.parts}>
            <thead><tr><th scope="col">Part</th><th scope="col">Bets</th><th scope="col">P/L</th><th scope="col">ROI</th></tr></thead>
            <tbody>
              {record && <tr><th scope="row">Listed bet by bet</th><td>{count(record.bets)}</td><td>{units(record.profit)}</td><td>{percent(record.roi)}</td></tr>}
              <tr><th scope="row">Earlier summary, football</th><td>{count(props.total_bets)}</td><td>{units(props.total_profit)}</td><td>{percent(calculateROI(props.total_profit, props.total_stake))}</td></tr>
              <tr><th scope="row">Earlier summary, tennis</th><td>{count(tennis.total_bets)}</td><td>{units(tennis.total_profit)}</td><td>{percent(calculateROI(tennis.total_profit, tennis.total_stake))}</td></tr>
            </tbody>
            {record && <tfoot><tr><th scope="row">All together</th><td>{count(all.bets)}</td><td>{units(all.profit)}</td><td>{percent(all.roi)}</td></tr></tfoot>}
          </table>
          <p className={styles.note}>The earlier summary runs from October 2024 to January 2026. It has no list behind it, counts every stake as 1 unit, and includes estimates. To check us, use the listed bets.</p>
        </section>
      </div>

      {record && <>
        <section className={styles.section} aria-labelledby="quality">
          <h2 id="quality">Is it an edge, or variance?</h2>
          <div className={styles.variance}>
            <div><p className={styles.verdict} data-position={record.position}>{rangeLabel[record.position]}</p>
              <p>With no edge at these odds and stakes, 95 in 100 records would finish between {percent(record.range.low)} and {percent(record.range.high)}. Ours is at {percent(record.roi)}.{record.position === "above" ? " That is hard to explain by luck alone, but it is not proof." : ""}</p></div>
            <div className={styles.strip} role="img" aria-label={`Variance range from ${percent(record.range.low)} to ${percent(record.range.high)}, our ROI ${percent(record.roi)}`}>
              <span className={styles.track}><i className={styles.band} style={{ left: at(record.range.low), right: `calc(100% - ${at(record.range.high)})` }} /><i className={styles.middle} style={{ left: at(0) }} /><i className={styles.mark} style={{ left: at(record.roi) }} /></span>
              <span className={styles.scale}><b style={{ left: at(record.range.low) }}>{percent(record.range.low)}</b><b style={{ left: at(0) }}>0%</b><b style={{ left: at(record.range.high) }}>{percent(record.range.high)}</b></span>
            </div>
          </div>
          <dl className={styles.figures}>
            <div><dt>Strike rate</dt><dd>{record.strikeRate.toFixed(1)}%</dd><dd>{record.breakEven !== null && <>Break-even at these odds: {record.breakEven.toFixed(1)}%</>}</dd></div>
            <div><dt>Average odds</dt><dd>{record.averageOdds?.toFixed(2) ?? "n/a"}</dd><dd>Average stake {record.averageStake.toFixed(2)}u</dd></div>
            <div><dt>Biggest drawdown</dt><dd>{record.drawdown.units.toFixed(1)}u</dd><dd>High point to low point, day by day</dd></div>
            <div><dt>Longest losing run</dt><dd>{record.losingRun} bets</dd><dd>One loser after another</dd></div>
          </dl>
        </section>

        <section className={styles.section} aria-labelledby="market-records">
          <h2 id="market-records">By competition</h2>
          <p>Listed bets only. Under {SMALL} bets, a yield says very little, so those rows are dimmed.</p>
          <div className={styles.tables}>{groups.map(group => <div key={group.market} className={styles.tableBox}>
            <table><caption className="sr-only">{MARKETS[group.market].name}</caption><Heads first={MARKETS[group.market].name} />
              <tbody>{group.competitions.map(row => <tr key={row.category} data-small={row.bets < SMALL || undefined}><th scope="row">{competition(group.market, row.category)}</th><Cells row={row} /></tr>)}</tbody>
              <tfoot><tr><th scope="row">Total</th><Cells row={group} /></tr></tfoot></table>
            <Link href={MARKETS[group.market].href} prefetch={false} className={styles.more}>{MARKETS[group.market].link}</Link>
          </div>)}</div>
        </section>
      </>}

      {months.length > 0 && <section id="monthly" className={styles.section} aria-labelledby="months">
        <h2 id="months">Month by month</h2>
        <p>Football and tennis together, listed bets only.</p>
        <div className={styles.tableBox}><table className={styles.months}>
          <thead><tr><th scope="col">Month</th><th scope="col" className={styles.barHead}><span className="sr-only">Profit bar</span></th><th scope="col">Bets</th><th scope="col" className={styles.wide}>W-L</th><th scope="col" className={styles.wide}>Staked</th><th scope="col">P/L</th><th scope="col">ROI</th></tr></thead>
          <tbody>{months.map(row => <tr key={row.month}><th scope="row">{month(row.month)}</th>
            <td className={styles.barCell} aria-hidden="true"><i data-tone={tone(row.total_profit)} style={{ width: `${Math.abs(row.total_profit) / tallest * 100}%` }} /></td>
            <Cells row={{ bets: row.total_bets, wins: row.wins, losses: row.losses, staked: row.total_stake, profit: row.total_profit, roi: row.roi }} /></tr>)}</tbody>
        </table></div>
      </section>}

      <section id="record-method" className={`${styles.section} ${styles.method}`} aria-labelledby="method">
        <h2 id="method">How we keep the record</h2>
        <ul>
          <li><strong>One price.</strong> The odds and bookmaker named when the tip went up.</li>
          <li><strong>One result.</strong> Won, lost or void. A void bet returns the stake and counts for nothing.</li>
          <li><strong>Units, not pounds.</strong> P/L is profit or loss in units. ROI is P/L ÷ units staked.</li>
          <li><strong>Settled bets only.</strong> Open bets join the record once they have a result.</li>
        </ul>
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
