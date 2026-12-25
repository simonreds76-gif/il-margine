import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PenaltyTakerPortrait from "@/components/PenaltyTakerPortrait";
import RelatedLinks from "@/components/RelatedLinks";
import WorldCupPenaltyList from "@/components/WorldCupPenaltyList";
import styles from "@/components/penalty-pages.module.css";
import { BASE_URL } from "@/lib/config";
import { inSentence, penaltiesOf, readWorldCupTeams, shootoutsOf, worldCupOfficialName, worldCupTeamDescription, worldCupTeamFaq, worldCupTeamLead, worldCupTeamName, worldCupTeamTitle, WORLD_CUP_ORDER_DATE, WORLD_CUP_PAGES_UPDATED, WORLD_CUP_PATH, WORLD_CUP_PENALTIES_URL } from "@/lib/world-cup-penalties";

type PageProps = { params: Promise<{ teamSlug: string }> };

export async function generateStaticParams() {
  return (await readWorldCupTeams()).map(team => ({ teamSlug: team.slug }));
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { teamSlug } = await params, team = (await readWorldCupTeams()).find(row => row.slug === teamSlug);
  if (!team) return { title: "World Cup penalty taker" };
  const title = worldCupTeamTitle(team), description = worldCupTeamDescription(team), url = `${BASE_URL}${team.url}`;
  return {
    title, description, alternates: { canonical: url },
    keywords: [`${team.name} penalty taker`, `who is ${team.name} penalty taker`, `who takes penalties for ${team.name}`, `${team.name} penalty taker world cup 2026`, `${team.name} world cup 2026 penalties`],
    openGraph: { type: "article", title: `${title} | Il Margine`, description, url, siteName: "Il Margine", images: [{ url: `${BASE_URL}/banner.png`, width: 1200, height: 400, alt: `${team.name} penalty taker for World Cup 2026` }] },
    twitter: { card: "summary_large_image", title: `${title} | Il Margine`, description, images: [`${BASE_URL}/banner.png`] },
    robots: { index: true, follow: true },
  };
}

export default async function WorldCupTeamPenaltyPage({ params }: PageProps) {
  const { teamSlug } = await params, teams = await readWorldCupTeams();
  const index = teams.findIndex(row => row.slug === teamSlug), team = teams[index];
  if (!team) notFound();
  const penalties = penaltiesOf(team.key), shootouts = shootoutsOf(team.key), faq = worldCupTeamFaq(team), url = `${BASE_URL}${team.url}`;
  const scored = penalties.filter(row => row.outcome === "scored").length;
  // The rest of the group first, then the countries after this one in the list, so every country is linked from others.
  const group = teams.filter(row => row.group === team.group && row !== team);
  const others = [...group, ...teams.slice(index + 1), ...teams.slice(0, index)].filter((row, i, all) => all.indexOf(row) === i).slice(0, 8);
  const json = [
    { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: [{ name: "Home", item: BASE_URL }, { name: "Penalty Takers", item: `${BASE_URL}/penalty-takers` }, { name: "World Cup 2026 Penalty Takers", item: WORLD_CUP_PENALTIES_URL }, { name: team.name, item: url }].map((step, i) => ({ "@type": "ListItem", position: i + 1, ...step })) },
    { "@context": "https://schema.org", "@type": "WebPage", name: worldCupTeamTitle(team), description: worldCupTeamDescription(team), url, dateModified: WORLD_CUP_PAGES_UPDATED, about: { "@type": "SportsTeam", name: team.name, sport: "Association football" }, isPartOf: { "@type": "CollectionPage", name: "World Cup 2026 Penalty Takers", url: WORLD_CUP_PENALTIES_URL } },
    { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: faq.map(item => ({ "@type": "Question", name: item.question, acceptedAnswer: { "@type": "Answer", text: item.answer } })) },
  ];
  return <div>
    {json.map((data, i) => <script key={i} type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(data) }} />)}
    <main id="main-content" className="site-container">
      <PageHeading title={`${team.name} penalty taker`} crumb={team.name} trail={[{ href: "/penalty-takers", label: "Penalty takers" }, { href: WORLD_CUP_PATH, label: "World Cup 2026" }]}
        // eslint-disable-next-line @next/next/no-img-element
        mark={<img src={team.crest} alt={`${team.name} crest`} width={72} height={72} className={styles.crest} />}
        meta={<><span>World Cup 2026</span><span>Group {team.group}</span>{worldCupOfficialName(team) && <span>Listed by FIFA as {worldCupOfficialName(team)}</span>}<span>Order as it stood on {WORLD_CUP_ORDER_DATE}</span></>}>
        <p>{worldCupTeamLead(team)}</p></PageHeading>
      <div className={styles.answer}>
        <section className={styles.panel} aria-labelledby="penalty-order">
          <h2 id="penalty-order">Penalty order</h2>
          <div className={styles.first}><PenaltyTakerPortrait name={team.first} src={team.photos[0] ?? team.crest} rank={1} size="hero" /><div><small>First choice</small><strong>{team.first}</strong></div></div>
          <ol className={styles.deputies} start={2}><li><PenaltyTakerPortrait name={team.second} src={team.photos[1] ?? team.crest} rank={2} /><div><small>Second choice</small><strong>{team.second}</strong></div></li></ol>
        </section>
        <section className={styles.panel} aria-labelledby="at-the-world-cup">
          <div className={styles.panelHead}><h2 id="at-the-world-cup">At the World Cup</h2>{penalties.length > 0 && <p><b>{scored}</b> scored from <b>{penalties.length}</b></p>}</div>
          {penalties.length ? <WorldCupPenaltyList rows={penalties} first={team.first} /> : <p className={styles.quiet}>No penalty in any of their matches.</p>}
          {shootouts.map(row => <p key={row.date} className={styles.quiet}>{row.winner === team.key ? `Won a shoot-out ${row.score} against ${inSentence(worldCupTeamName(row.loser))}` : `Lost a shoot-out ${row.score} to ${inSentence(worldCupTeamName(row.winner))}`} in the {row.round[0].toLowerCase() + row.round.slice(1)}.</p>)}
        </section>
      </div>
      <section className={`${styles.panel} ${styles.why}`} aria-labelledby="why-order">
        <h2 id="why-order">Why this order</h2>
        <p>{team.why}</p>
        <h3>Penalties before the tournament</h3>
        <ul className={styles.log}>{team.log.map(row => <li key={row.date + row.text}><span>{row.date}</span><span>{row.text}</span></li>)}</ul>
      </section>
      <section className={styles.section} aria-labelledby="questions">
        <h2 id="questions">{team.name} penalty taker FAQ</h2>
        <div className={styles.qa}>{faq.map(item => <div key={item.question}><h3>{item.question}</h3><p>{item.answer}</p></div>)}</div>
      </section>
      <section className={styles.section} aria-labelledby="other-teams">
        <div className={styles.sectionHead}><h2 id="other-teams">Other World Cup penalty takers</h2><Link href={WORLD_CUP_PATH} prefetch={false}>All 48 teams</Link></div>
        <ul className={styles.others}>{others.map(row => <li key={row.slug}><Link href={row.url} prefetch={false}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={row.crest} alt="" width={34} height={34} loading="lazy" className={styles.crest} /><span><strong>{row.name} penalty taker</strong>{row.first}</span></Link></li>)}</ul>
      </section>
      <RelatedLinks title="Useful next" links={[
        { href: "/penalty-takers", title: "Club penalty takers", description: "All 96 clubs in the top five leagues, this season." },
        { href: "/penalty-news", title: "Penalty News", description: "A report on every league penalty." },
      ]} />
    </main><Footer /></div>;
}
