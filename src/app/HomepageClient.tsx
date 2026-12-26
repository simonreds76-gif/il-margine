"use client";
import { buildCombinedStats, type CombinedMarketStats } from "@/lib/homepage-record";
import HomeFixtures from "@/components/HomeFixtures";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { type Bet, type Bookmaker, type MarketStats } from "@/lib/supabase";
import { getBaselineDisplayStats } from "@/lib/baseline";
import TipRow from "@/components/tips/TipRow";
import tips from "@/components/tips/tips.module.css";
import { signedUnits } from "@/lib/tip-words";
import TodaysEdge from "@/components/TodaysEdge";
import ToolEmblem, { emblemForHref } from "@/components/ToolEmblem";
import "./home-refine.css";
import HomePerformanceRecord from "@/components/HomePerformanceRecord";
import Footer from "@/components/Footer";
import MonthlyBreakdownSection from "@/components/MonthlyBreakdownSection";
import type { MonthRow } from "@/components/MonthlyBreakdown";
import { publicTipPath } from "@/lib/tip-seo";

type HomepageBet = Bet & {
  bookmaker?: Bookmaker | Bookmaker[] | null;
};

type HomepageClientProps = {
  initialMonthly?: { show: boolean; rows: MonthRow[] };
  initialMonthlyBySport?: Partial<Record<'props' | 'tennis', { show: boolean; rows: MonthRow[] }>>;
  initialMarketStats?: MarketStats[];
  initialRecentBets?: HomepageBet[];
  initialPendingBets?: HomepageBet[];
  initialLast7?: { total: number; count: number } | null;
};

export default function HomepageClient({
  initialMonthly,
  initialMonthlyBySport,
  initialMarketStats = [],
  initialRecentBets = [],
  initialPendingBets = [],
  initialLast7 = null,
}: HomepageClientProps) {
  const [recentBets, setRecentBets] = useState<HomepageBet[]>(initialRecentBets);
  const [pendingBets, setPendingBets] = useState<HomepageBet[]>(initialPendingBets);
  const [last7DaysProfit, setLast7DaysProfit] = useState<number | null>(initialLast7?.total ?? null);
  const [last7DaysCount, setLast7DaysCount] = useState<number>(initialLast7?.count ?? 0);
  const [last7Error, setLast7Error] = useState<boolean>(!initialLast7);
  const [recordStatus, setRecordStatus] = useState<"loaded" | "historical" | "unavailable">(initialMarketStats.length ? "loaded" : "historical");
  const [combinedStats, setCombinedStats] = useState<{
    props: CombinedMarketStats;
    tennis: CombinedMarketStats;
    overall: CombinedMarketStats;
  } | null>(() => (initialMarketStats.length ? buildCombinedStats(initialMarketStats) : null));
  const hasInitialPayload = initialMarketStats.length > 0 || initialRecentBets.length > 0 || initialPendingBets.length > 0;

  const calculateCombinedStats = (liveStats: MarketStats[]) => {
    setCombinedStats(buildCombinedStats(liveStats));
  };

  const refreshInFlight = useRef(false);
  const lastRefreshStarted = useRef(0);

  const fetchData = useCallback(async () => {
    // A tab switch fires both focus and visibilitychange. Keep the displayed
    // record in place and avoid starting two requests.
    if (refreshInFlight.current || Date.now() - lastRefreshStarted.current < 1000) return;
    refreshInFlight.current = true;
    lastRefreshStarted.current = Date.now();
    try {
      const res = await fetch("/api/public-record?scope=home");
      const json = await res.json();
      if (!res.ok) throw new Error(json?.error || "Failed to load public homepage record");

      setRecentBets((json.recent ?? []) as HomepageBet[]);
      setPendingBets((json.pending ?? []) as HomepageBet[]);
      calculateCombinedStats((json.stats as MarketStats[] | null) ?? []);
      setRecordStatus(Array.isArray(json.stats) && json.stats.length ? "loaded" : "historical");
      setLast7Error(false);
      if (json.last7 && typeof json.last7.total === "number") {
        setLast7DaysProfit(json.last7.total);
        setLast7DaysCount(typeof json.last7.count === "number" ? json.last7.count : 0);
      } else {
        setLast7Error(true);
      }
    } catch (error) {
      console.error("Error fetching public homepage record:", error);
      setLast7Error(true);
      setRecordStatus("unavailable");
    } finally {
      refreshInFlight.current = false;
    }
  }, []);

  useEffect(() => {
    const initialFetchId = hasInitialPayload ? undefined : window.setTimeout(() => {
      void fetchData();
    }, 0);
    const handleFocus = () => {
      void fetchData();
    };
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        void fetchData();
      }
    };
    window.addEventListener("focus", handleFocus);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      if (initialFetchId !== undefined) window.clearTimeout(initialFetchId);
      window.removeEventListener("focus", handleFocus);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [fetchData, hasInitialPayload]);

  const displayStats = combinedStats ?? getBaselineDisplayStats();
  return (
    <div className="home-page min-h-screen bg-[#0f1117] text-slate-100">
      <main id="main-content">

      <section className="home-hero border-b border-slate-800/70 py-7 sm:py-10">
        <div className={`home-lead hf-container ${pendingBets.length > 1 ? "home-lead-busy" : "home-lead-light"}`}>
          <div className="home-lead-intro">
            <h1>Data driven betting.<br /><span>Tools for sharper decisions.</span></h1>
            <p className="home-lead-copy">Free football and tennis betting tips from our own models, and free tools to check a bet yourself. Compare player statistics, club and manager head to head records, and see what our past bets made.</p>
          </div>
          <div className="home-lead-picks"><TodaysEdge picks={pendingBets} lastSettled={recentBets[0] ?? null} last7Profit={last7DaysProfit} /></div>
          <div className="home-lead-record">
            <HomePerformanceRecord stats={displayStats} status={recordStatus} />
          </div>
        </div>
      </section>
      <HomeFixtures />
      <MonthlyBreakdownSection scope="combined" initialPayload={initialMonthly} bySport={initialMonthlyBySport} cards />
      {recentBets.length > 0 ? (
        <section className="site-section" id="results" aria-labelledby="results-title">
          <div className="hf-container">
            <div className="hf-heading"><div>
              <h2 id="results-title">Latest results</h2>
              <p>{last7DaysProfit != null && !last7Error && last7DaysCount > 0 ? <>Last 7 days: <b data-tone={last7DaysProfit > 0 ? "up" : last7DaysProfit < 0 ? "down" : undefined}>{signedUnits(last7DaysProfit)}</b> from {last7DaysCount} {last7DaysCount === 1 ? "bet" : "bets"}.</> : "Our last five settled tips."}</p>
            </div><Link className="hf-outline-link" prefetch={false} href="/track-record">Full track record</Link></div>
            <div className={tips.card}>{recentBets.slice(0, 5).map(bet => <TipRow key={bet.id} tip={{ ...bet, bookmaker: Array.isArray(bet.bookmaker) ? bet.bookmaker[0] : bet.bookmaker }} href={publicTipPath(bet)} match />)}</div>
            <p className="home-more"><Link href="/player-props#recent-results" prefetch={false}>All football results</Link><Link href="/tennis-tips#recent-results" prefetch={false}>All tennis results</Link></p>
          </div>
        </section>
      ) : null}

      <section className="site-section" id="tools">
        <div className="hf-container"><div className="hf-heading"><div><h2>Free betting tools</h2><p>Look up the numbers behind a bet yourself.</p></div><Link className="hf-outline-link" prefetch={false} href="/tools">All tools</Link></div>
          <div className="home-compact-directory">{[
            ["/football-atlas", "Football Return Atlas", "What backing each club made or lost, home and away."],
            ["/manager-atlas", "Manager Return Atlas", "What backing each manager made or lost, club by club."],
            ["/return-atlas", "Tennis Return Atlas", "What backing each player made or lost."],
            ["/tennis-matchup", "Tennis Matchup Lab", "Two players side by side: serve, return and past meetings."],
            ["/fair-odds-lab", "Fair Odds Lab", "Our goalscorer odds next to the bookmakers."],
            ["/penalty-takers", "Club penalty takers", "Who takes them at every club, and who is next."],
          ].map(([href,title,copy]) => <Link prefetch={false} href={href} key={href}><ToolEmblem small name={emblemForHref(href)} /><div><h3>{title}</h3><p>{copy}</p></div></Link>)}</div>
          <p className="home-more"><Link href="/resources" prefetch={false}>Betting guides</Link><Link href="/the-edge" prefetch={false}>How we find our bets</Link></p>
        </div>
      </section>
      </main>
      <Footer />
    </div>
  );
}
