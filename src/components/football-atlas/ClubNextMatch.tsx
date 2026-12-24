'use client';
import Image from 'next/image';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { ChanceBar, OddsBoxes, OddsPending } from '@/components/match-odds/MatchOdds';
import { useMatchOdds } from '@/components/match-odds/useMatchOdds';
import { currentOdds } from '@/lib/match-odds';
import styles from './ClubNextMatch.module.css';

export type NextMatch = { id: string; kickoff: string; league: string; sides: { name: string; crest: string | null; id: string }[] };
const when = new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/London' });

/** The club's next league match with the best UK odds. The coming few are passed in, so it moves on by itself after kick-off. */
export default function ClubNextMatch({ matches }: { matches: NextMatch[] }) {
  const { board, ready } = useMatchOdds(), [now, setNow] = useState(() => Date.parse(matches[0].kickoff) - 1);
  useEffect(() => { const tick = () => setNow(Date.now()), first = setTimeout(tick, 0), timer = setInterval(tick, 60000); return () => { clearTimeout(first); clearInterval(timer); }; }, []);
  const next = matches.find(m => Date.parse(m.kickoff) > now);
  if (!next) return null;
  const [home, away] = next.sides, names: [string, string] = [home.name, away.name], odds = currentOdds(board, { league: next.league, home: home.id, away: away.id, kickoff: next.kickoff }, now);
  return <section className={styles.next} aria-labelledby="next-match-title">
    <div><h2 id="next-match-title">Next match</h2><p>{next.sides.map((side, i) => <span key={side.id}>{i > 0 && <i>v</i>}{side.crest && <Image src={side.crest} alt="" width={30} height={30} unoptimized />}<b>{side.name}</b></span>)}</p>
      <time dateTime={next.kickoff}>{when.format(new Date(next.kickoff))} UK</time></div>
    <div className={styles.odds}>{odds ? <><OddsBoxes odds={odds} names={names} labels /><ChanceBar odds={odds} names={names} /></> : <OddsPending ready={ready} />}
      <Link href={`/football-atlas/fixtures?fixture=${encodeURIComponent(next.id)}#${next.id}`} prefetch={false}>All odds and past meetings</Link></div>
  </section>;
}
