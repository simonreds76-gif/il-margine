import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import Footer from "@/components/Footer";
import { BreadcrumbSchema } from "@/components/BreadcrumbSchema";
import PlayerProfitChart from "@/components/return-atlas/PlayerProfitChart";
import { bookNote } from "@/components/return-atlas/wta-data.mjs";
import photos from "@/data/wta-portraits.json";
import photoCredits from "@/data/wta-photo-credits.json";
import { countryFlag } from "@/lib/country-flag.mjs";
import { readWtaArchive, WTA_WORDS } from "@/lib/wta-archive.mjs";
import { pageCopy, playerDirectory, playerPage, signed } from "@/lib/atlas-player-pages.mjs";
import { VARIANCE_RANGE } from "@/lib/variance-range.mjs";
import styles from "@/components/return-atlas/player-pages.module.css";
import wta from "@/components/return-atlas/wta-pages.module.css";

export const dynamic = "force-static";
export const dynamicParams = false;
export const revalidate = false;

type Props = { params: Promise<{ slug: string }> };
type Move = { id: string; label: string; bets: number; roiOpening: number; roiClosing: number };
type Match = { id: string; date: string; opponent: string; slug: string | null; tournament: string; round: string; opened?: number; odds: number; won: boolean; profit: number };
type Line = { label: string; bets: number; wins: number; losses: number; profit: number; roi: number | null; winsAbove: number; slug?: string | null };

const base = "/return-atlas/wta/players";
const load = (slug: string) => {
  const data = readWtaArchive(), entry = playerDirectory(data).find(player => player.slug === slug);
  return entry ? { data, page: playerPage(data, entry.id) } : null;
};
const price = (value: number) => value < 1.05 ? String(value) : value.toFixed(2);
const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));

export function generateStaticParams() {
  return playerDirectory(readWtaArchive()).map(({ slug }) => ({ slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const found = load((await params).slug);
  if (!found) return {};
  const { title, description } = pageCopy(found.page, WTA_WORDS), url = `https://ilmargine.bet${base}/${found.page.slug}`;
  const images = [{ url: "https://ilmargine.bet/social/share-v3/tennis-atlas.png", width: 1200, height: 630, alt: "Il Margine Tennis Return Atlas" }];
  return { title, description, alternates: { canonical: url }, robots: { index: true, follow: true },
    openGraph: { title, description, url, siteName: "Il Margine", locale: "en_GB", type: "website", images },
    twitter: { card: "summary_large_image", title, description, images } };
}

function Returns({ id, title, first, rows, children }: { id: string; title: string; first: string; rows: Line[]; children?: ReactNode }) {
  if (!rows.length) return null;
  return <section className={styles.panel} aria-labelledby={id}>
    <h2 id={id}>{title}</h2>{children}
    <table><thead><tr><th scope="col">{first}</th><th scope="col">Matches</th><th scope="col" className={styles.wide}>Bets won–lost</th><th scope="col" className={styles.wide}>Wins vs expected</th><th scope="col">Profit</th><th scope="col">ROI</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.label} data-small={row.bets < 10 || undefined}>
        <th scope="row">{row.slug ? <Link href={`${base}/${row.slug}`} prefetch={false}>{row.label}</Link> : row.label}</th>
        <td>{row.bets}</td><td className={styles.wide}>{row.wins}–{row.losses}</td><td className={styles.wide}>{row.bets ? signed(row.winsAbove) : "–"}</td><td>{row.bets ? `${signed(row.profit)}u` : "–"}</td>
        {/* A player who was never the favourite has no favourite return: show a dash, not 0%. */}
        <td data-tone={row.roi === null ? undefined : row.profit >= 0 ? "up" : "down"}>{row.roi === null ? "–" : `${signed(row.roi)}%`}</td></tr>)}</tbody></table>
  </section>;
}

function Flag({ country }: { country?: string }) {
  const flag = countryFlag(country);
  // eslint-disable-next-line @next/next/no-img-element
  return flag ? <img className={wta.flag} src={flag} alt="" width={24} height={18} /> : null;
}

export default async function WomensPlayerRecordPage({ params }: Props) {
  const found = load((await params).slug);
  if (!found) notFound();
  const { data, page } = found, { player, all } = page, copy = pageCopy(page, WTA_WORDS);
  // A photo is shown only when one is saved under this exact women's id.
  const portrait = (photos.players as Record<string, { url: string }>)[player.id];
  const credit = (photoCredits.players as Record<string, { author: string; source: string; licence: string; licenceUrl?: string }>)[player.id];
  const scores = data.details(), record = `/return-atlas/wta?player=${player.id}`, url = `https://ilmargine.bet${base}/${page.slug}`;
  return <>
    <main className={styles.page}>
      <BreadcrumbSchema crumbs={[{ name: "Return Atlas", url: "https://ilmargine.bet/return-atlas" }, { name: "Women", url: "https://ilmargine.bet/return-atlas/wta" }, { name: "Players", url: `https://ilmargine.bet${base}` }, { name: player.name, url }]} />
      <nav aria-label="Breadcrumb" className={styles.breadcrumb}><Link href="/return-atlas" prefetch={false}>Return Atlas</Link><span aria-hidden="true">/</span><Link href="/return-atlas/wta" prefetch={false}>Women</Link><span aria-hidden="true">/</span><Link href={base} prefetch={false}>Players</Link><span aria-hidden="true">/</span><span>{player.name}</span></nav>
      <header className={styles.hero}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {portrait?.url && <img src={portrait.url} alt={player.name} width={96} height={96} />}
        <div><h1>{player.name} <span>betting record</span></h1><p><Flag country={player.country} />WTA main draw · {player.country} · {day(page.first)} to {day(page.last)}</p></div>
      </header>
      <dl className={styles.stats}>
        <div><dt>ROI</dt><dd data-tone={all.profit >= 0 ? "up" : "down"}>{signed(all.roi!)}%</dd></div>
        <div><dt>Profit at 1u</dt><dd data-tone={all.profit >= 0 ? "up" : "down"}>{signed(all.profit)}u</dd></div>
        <div><dt>Matches</dt><dd>{all.bets}</dd><dd>{all.wins}–{all.losses} won–lost</dd></div>
        <div><dt>Wins vs expected</dt><dd data-tone={all.winsAbove >= 0 ? "up" : "down"}>{signed(all.winsAbove)}</dd><dd>{all.expectedWins.toFixed(1)} expected</dd></div>
      </dl>
      <section className={styles.panel} aria-labelledby="answer">
        <h2 id="answer">{copy.question}</h2>
        <p>{copy.answer} {copy.luck} {VARIANCE_RANGE}</p><p>{copy.split}</p>
        <p className={wta.price}><strong>Prices.</strong> {bookNote(data.book)} No model is used.</p>
        <PlayerProfitChart name={player.name} curve={page.curve} band={page.band} dates={page.dates} />
        <div className={styles.actions}><Link href={record} prefetch={false}>Filter this record →</Link><Link href="/return-atlas/wta/odds" prefetch={false}>The whole tour by price →</Link></div>
      </section>
      <Returns id="roles" title="Favourite, underdog or against" first="Bet" rows={page.roles}><p>The favourite is the player with the shorter price.</p></Returns>
      <Returns id="surface" title={`${player.name} by surface`} first="Surface" rows={page.surfaces} />
      <Returns id="season" title="By season" first="Season" rows={page.seasons} />
      <Returns id="odds" title="By odds" first="Her price" rows={page.odds} />
      <Returns id="opponents" title="Most played opponents" first="Opponent" rows={page.opponents}><p>What backing {player.name} returned against each opponent.</p></Returns>
      <Returns id="tournaments" title="By tournament" first="Tournament" rows={page.tournaments}><p>Tournaments with five or more matches.</p></Returns>
      <Returns id="levels" title="By level" first="Level" rows={page.levels} />
      <Returns id="rounds" title="By round" first="Round" rows={page.rounds} />
      {page.moves.covered > 0 && <section className={styles.panel} aria-labelledby="moves"><h2 id="moves">Opening to closing price</h2>
        <p>How her Pinnacle price moved before the match, and what backing her returned at each price. {page.moves.covered} of {all.bets} matches have both.</p>
        <table><thead><tr><th scope="col">Move</th><th scope="col">Matches</th><th scope="col">ROI at opening</th><th scope="col">ROI at closing</th></tr></thead>
          <tbody>{(page.moves.groups as Move[]).filter(group => group.bets).map(group => <tr key={group.id} data-small={group.bets < 10 || undefined}><th scope="row">{group.label}</th><td>{group.bets}</td>
            <td data-tone={group.roiOpening >= 0 ? "up" : "down"}>{signed(group.roiOpening)}%</td><td data-tone={group.roiClosing >= 0 ? "up" : "down"}>{signed(group.roiClosing)}%</td></tr>)}</tbody></table></section>}
      <section className={styles.panel} aria-labelledby="latest"><h2 id="latest">Latest 10 matches</h2>
        <table><thead><tr><th scope="col">Match</th><th scope="col">Odds</th><th scope="col" className={styles.wide}>Result</th><th scope="col">Profit</th></tr></thead>
          <tbody>{(page.latest as Match[]).map(match => <tr key={match.id}><th scope="row">{match.slug ? <Link href={`${base}/${match.slug}`} prefetch={false}>{match.opponent}</Link> : match.opponent}
            <small>{day(match.date)} · {match.tournament} · {match.round} · {scores.get(match.id)?.score}</small></th>
            <td>{price(match.odds)}{match.opened ? <small>opened {price(match.opened)}</small> : null}</td><td className={styles.wide}>{match.won ? "Won" : "Lost"}</td><td data-tone={match.won ? "up" : "down"}>{signed(match.profit, 2)}u</td></tr>)}</tbody></table>
        <div className={styles.actions}><Link href={record} prefetch={false}>See every match →</Link></div>
      </section>
      <p className={styles.note}>1 unit on every finished WTA main-draw match at the recorded price. Retirements, walkovers, qualifying and WTA 125 events are not included here. Rows with fewer than 10 matches are dimmed. Past results, not a forecast. 18+ {credit && <>Photo: {credit.author}, <a href={credit.source}>Wikimedia Commons</a>, {credit.licenceUrl ? <a href={credit.licenceUrl}>{credit.licence}</a> : credit.licence}, cropped. </>}<Link href="/return-atlas/credits" prefetch={false}>Data &amp; photo credits</Link></p>
    </main>
    <Footer />
  </>;
}
