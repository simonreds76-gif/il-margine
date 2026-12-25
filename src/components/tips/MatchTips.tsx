"use client";

import { useMemo, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { getDisplayBetCategory } from "@/lib/bet-category";
import { formatMatchDate } from "@/lib/format";
import { smallTeamLogo } from "@/lib/small-team-logo";
import type { Bet } from "@/lib/supabase";
import { resolveTeamLogoPath } from "@/lib/team-logos";
import { groupTipsByMatch, matchName } from "@/lib/tip-match";
import { publicTipPath } from "@/lib/tip-seo";
import { signedUnits, tone } from "@/lib/tip-words";
import TipRow from "./TipRow";
import styles from "./tips.module.css";

type Match = { key: string; event: string; teams: [string, string] | null; category: string; date: string | null; bets: Bet[]; profit: number; score: string };
const STEP = 24;

function byMatch(bets: Bet[], settled: boolean): Match[] {
  return groupTipsByMatch(bets).map((tips): Match => {
    const event = matchName(tips), first = tips[0], sides = event.split(/\s+(?:vs?\.?|@|-|\u2013|\u2014)\s+/i);
    const count = (status: string) => tips.filter(tip => tip.status === status).length;
    return {
      key: `${first.match_date || "no-date"}::${first.id}`, event, bets: tips,
      teams: sides.length > 1 ? [sides[0].trim(), sides.slice(1).join(" ").trim()] : null,
      category: getDisplayBetCategory({ market: first.market, category: first.category, event: first.event }),
      date: tips.find(tip => tip.match_date)?.match_date ?? null,
      profit: tips.reduce((total, tip) => total + (Number(tip.profit_loss) || 0), 0),
      score: [[count("won"), "won"], [count("lost"), "lost"], [count("void"), "void"]].filter(([n]) => n).map(([n, word]) => `${n} ${word}`).join(", "),
    };
  }).sort((a, b) => (settled ? -1 : 1) * (a.date || "").localeCompare(b.date || ""));
}

function Crest({ team, category, saved }: { team: string; category: string; saved?: string | null }) {
  const [failed, setFailed] = useState(false);
  // Old cached payloads omit the field; an explicit null never triggers a name guess.
  const src = saved === undefined ? resolveTeamLogoPath(team, category) : saved;
  return <span data-testid="team-crest" className={styles.crest} title={team}>{src && !failed
    ? <Image src={smallTeamLogo(src, 64) as string} alt="" width={30} height={30} unoptimized onError={() => setFailed(true)} />
    : team.replace(/[.'-]/g, " ").split(/\s+/).filter(Boolean).slice(0, 2).map(word => word[0]).join("").toUpperCase()}</span>;
}

function Heading({ match }: { match: Match }) {
  const crests = match.bets.find(tip => tip.fixtureCrests)?.fixtureCrests;
  return <>
    {match.teams && <span className={styles.crests}><Crest team={match.teams[0]} category={match.category} saved={crests?.home} /><Crest team={match.teams[1]} category={match.category} saved={crests?.away} /></span>}
    <span className={styles.match}><strong>{match.event}</strong><small>{formatMatchDate(match.date)}, {match.bets.length} {match.bets.length === 1 ? "tip" : "tips"}</small></span>
  </>;
}

const Chevron = <svg className={styles.chevron} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>;

/** Tips waiting for a result: every match open. */
export function OpenMatchTips({ bets }: { bets: Bet[] }) {
  const matches = useMemo(() => byMatch(bets, false), [bets]);
  return <div className={styles.matches} data-testid="player-props-match-groups">{matches.map(match => <article key={match.key} className={styles.card}>
    <h3><Link href={publicTipPath(match.bets[0])} prefetch={false} className={styles.head} aria-label={`${match.event}, match page`}><Heading match={match} />{Chevron}</Link></h3>
    {match.bets.map(bet => <TipRow key={bet.id} tip={bet} href={publicTipPath(bet)} />)}
  </article>)}</div>;
}

/** Settled tips: one line per match, opened to see its tips. */
export function SettledMatchTips({ bets }: { bets: Bet[] }) {
  const matches = useMemo(() => byMatch(bets, true), [bets]);
  const [shown, setShown] = useState(STEP);
  return <div data-testid="player-props-match-groups">
    <div className={styles.card}>{matches.slice(0, shown).map((match, index) => <details key={match.key} className={styles.settled} open={index === 0}>
      <summary className={styles.head}><Heading match={match} /><span className={styles.score}><b data-tone={tone(match.profit)}>{signedUnits(match.profit)}</b><small>{match.score}</small></span>{Chevron}</summary>
      {match.bets.map(bet => <TipRow key={bet.id} tip={bet} href={publicTipPath(bet)} />)}
    </details>)}</div>
    {matches.length > shown && <button type="button" className={styles.more} onClick={() => setShown(n => n + STEP)}>Show {Math.min(STEP, matches.length - shown)} more matches <span>({shown} of {matches.length} shown)</span></button>}
    {/* Plain links keep every older match page reachable without JavaScript. */}
    {matches.length > STEP && <details className={styles.older} data-testid="older-match-links"><summary>All older match pages</summary>
      <ul>{matches.slice(STEP).map(match => <li key={match.key}><Link href={publicTipPath(match.bets[0])} prefetch={false}>{match.event}</Link> <small>{formatMatchDate(match.date)}</small></li>)}</ul></details>}
  </div>;
}
