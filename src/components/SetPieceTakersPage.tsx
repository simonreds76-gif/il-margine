import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PenaltyBoard from "@/components/PenaltyBoard";
import PenaltyTakerPortrait from "@/components/PenaltyTakerPortrait";
import RelatedLinks from "@/components/RelatedLinks";
import TakerTabs from "@/components/TakerTabs";
import { CLUB_LEAGUES, type ClubPenaltyLeague } from "@/lib/club-penalty-takers";
import { SET_PIECE_SEASON } from "@/lib/club-set-pieces";
import { BASE_URL } from "@/lib/config";
import { newsDate } from "@/lib/penalty-news";
import { inLeague, rankedTakers, setPieceFaq, setPieceRows, SET_PIECE_KINDS, totals, type SetPieceKind } from "@/lib/set-piece-pages";
import styles from "./penalty-pages.module.css";

const POPULAR = ["arsenal", "chelsea", "liverpool", "manchester-city", "manchester-united", "ac-milan", "inter", "juventus", "barcelona", "real-madrid", "bayern-munich", "paris-saint-germain"];

/** Corner takers or free-kick takers, for one league or for all five. `league` is left out on the main page. */
export default function SetPieceTakersPage({ kind, leagues, league }: { kind: SetPieceKind; leagues: ClubPenaltyLeague[]; league?: ClubPenaltyLeague }) {
  const { slug, many, title, heading } = SET_PIECE_KINDS[kind], corners = kind === "corners";
  const shown = league ? [league] : leagues, rows = shown.flatMap(item => setPieceRows(kind, item)), sum = totals(shown);
  const ranked = rankedTakers(kind, shown, corners ? 10 : 100);
  const where = league ? inLeague(league.label) : "in the top five leagues", faq = setPieceFaq(kind, where, ranked, sum);
  const url = `${BASE_URL}/${slug}${league ? `/${league.key}` : ""}`, name = `${league ? `${league.label} ` : ""}${title} ${SET_PIECE_SEASON}`;
  const trail = [{ name: "Home", item: BASE_URL }, { name: title, item: `${BASE_URL}/${slug}` }, ...(league ? [{ name: league.label, item: url }] : [])];
  const data = [
    { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: trail.map((step, i) => ({ "@type": "ListItem", position: i + 1, ...step })) },
    { "@context": "https://schema.org", "@type": "CollectionPage", name, url, inLanguage: "en-GB", dateModified: sum.through,
      mainEntity: { "@type": "ItemList", numberOfItems: rows.length, itemListElement: rows.map((row, i) => ({ "@type": "ListItem", position: i + 1, name: `${row.club} ${many}${row.players[0] ? `: ${row.players.map(player => player.name).join(", ")}` : ""}`, url: `${BASE_URL}${row.url}` })) } },
    { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: faq.map(item => ({ "@type": "Question", name: item.question, acceptedAnswer: { "@type": "Answer", text: item.answer } })) },
  ];
  const other = SET_PIECE_KINDS[corners ? "freeKicks" : "corners"], at = league ? `/${league.key}` : "";

  return <div>
    {data.map(item => <script key={item["@type"]} type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(item) }} />)}
    <main className="site-container">
      <PageHeading title={league ? `${league.label} ${many}` : `Club ${many} ${SET_PIECE_SEASON}`} crumb={league?.label ?? heading} trail={league ? [{ href: `/${slug}`, label: heading }] : []} icon={corners ? "corner" : "free-kick"}
        // eslint-disable-next-line @next/next/no-img-element
        mark={league ? <span className={styles.logo}><img src={league.logoPath} alt="" width={52} height={52} /></span> : undefined}
        meta={<><span>Season {SET_PIECE_SEASON}</span><span>League matches to <time dateTime={sum.through}>{newsDate(sum.through)}</time></span></>}>
        <p>{corners
          ? `Who takes the corners at all ${rows.length} clubs${league ? "" : " in the top five leagues"}. Counted from every league match this season: ${sum.corners.toLocaleString("en-GB")} corners in ${sum.matches} matches.`
          : `Who shoots the direct free kicks at all ${rows.length} clubs${league ? "" : " in the top five leagues"}. Counted from every league match this season: ${sum.freeKicks.toLocaleString("en-GB")} free kicks shot at goal, ${ranked.reduce((n, row) => n + row.count, 0)} scored.`}</p></PageHeading>
      <TakerTabs here={slug} league={league?.key} />
      {league && <nav className={`${styles.leagues} ${styles.tabs}`} aria-label="Leagues">
        <Link href={`/${slug}`} prefetch={false}>All leagues</Link>
        {CLUB_LEAGUES.map(item => <Link key={item.key} href={`/${slug}/${item.key}`} prefetch={false} aria-current={item.key === league.key ? "page" : undefined}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={item.logoPath} alt="" width={26} height={26} />{item.label}</Link>)}
      </nav>}
      <PenaltyBoard rows={rows} labels={["Takes most", "Next", "Then"]} total="This season" nobody="No one else"
        first={league ? undefined : rows.filter(row => POPULAR.includes(row.slug)).map(row => row.url)}
        leagues={league ? [] : leagues.map(item => ({ key: item.key, label: item.label, logo: item.logoPath }))}
        example={`${rows[0]?.club}, ${rows[1]?.players[0]?.name ?? rows[1]?.club}…`} />
      <p className={styles.foot}>{corners ? "Corners in league matches." : "Free kicks shot straight at goal in league matches. Crossed free kicks are not counted."} Players who have left the club are not listed. When the season’s leader has taken none in the last three matches, the player who takes them now comes first.</p>

      {ranked.length > 0 && <section className={styles.section} aria-labelledby="most">
        <h2 id="most">{corners ? `Most corners taken ${where}` : `Goals from direct free kicks ${where}`}</h2>
        <ol className={styles.ranked}>{ranked.map(row => <li key={row.key}><Link href={row.url} prefetch={false}>
          <PenaltyTakerPortrait name={row.name} src={row.photo} rank={1 + ranked.findIndex(other => other.count === row.count)} size="medium" />
          <span><strong>{row.name}</strong>{row.club}</span>
          <span><b>{row.count}</b>{corners ? "corners" : row.last ? newsDate(row.last) : ""}</span></Link></li>)}</ol>
      </section>}

      {!league && <section className={styles.section} aria-labelledby="leagues">
        <h2 id="leagues">By league</h2>
        <ul className={styles.guides}>{leagues.map(item => {
          const mine = totals([item]), best = rankedTakers(kind, [item]);
          return <li key={item.key}><Link href={`/${slug}/${item.key}`} prefetch={false}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={item.logoPath} alt="" width={46} height={46} loading="lazy" /><strong>{item.label}</strong>{corners
              ? <>{mine.corners.toLocaleString("en-GB")} corners<br />Most: {best[0]?.name}, {best[0]?.count}</>
              : <>{mine.freeKicks} free kicks shot<br />{best.reduce((n, row) => n + row.count, 0)} scored</>}</Link></li>;
        })}</ul>
      </section>}

      <section className={styles.section} aria-labelledby="questions">
        <h2 id="questions">{league ? `${league.label} ${many}` : heading} FAQ</h2>
        <div className={styles.qa}>{faq.map(item => <div key={item.question}><h3>{item.question}</h3><p>{item.answer}</p></div>)}</div>
      </section>
      <RelatedLinks title="Useful next" links={[
        { href: `/${other.slug}${at}`, title: `${league ? `${league.label} ` : "Club "}${other.many}`, description: corners ? "Who shoots them, and who has scored one." : "Who takes them, and how many." },
        { href: `/penalty-takers${at}`, title: `${league ? `${league.label} ` : "Club "}penalty takers`, description: "First, second and third choice at every club." },
        { href: "/fair-odds-lab/aerial", title: "Air Control", description: "Who is most likely to head a shot in each match." },
        { href: "/football-atlas/fixtures", title: "Football Matchday", description: `Best UK odds for every coming match.` },
      ]} />
    </main>
    <Footer />
  </div>;
}
