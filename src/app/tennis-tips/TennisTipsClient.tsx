"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PlayerReturnsLinks from "@/components/PlayerReturnsLinks";
import PopularPlayers from "@/components/PopularPlayers";
import RelatedLinks from "@/components/RelatedLinks";
import LeaguePicker, { type League } from "@/components/tips/LeaguePicker";
import MonthTable from "@/components/tips/MonthTable";
import RecordPanel from "@/components/tips/RecordPanel";
import TipRow from "@/components/tips/TipRow";
import styles from "@/components/tips/tips.module.css";
import { BASELINE_STATS, calculateROI, calculateWinRate } from "@/lib/baseline";
import { normalizeBetCategory } from "@/lib/bet-category";
import type { CategoryProgressionRow } from "@/lib/profit-progression";
import { settledRecordCount } from "@/lib/settled-record-count";
import { Bet, CategoryStats } from "@/lib/supabase";
import { publicTipPath } from "@/lib/tip-seo";
import { unchangedPublicRows } from "@/lib/unchanged-public-rows";

type TennisTipsClientProps = {
  initialPendingBets?: Bet[];
  initialRecentBets?: Bet[];
  initialStats?: CategoryStats[];
  initialProgressionRows?: CategoryProgressionRow[];
};

const categoryConfig: League[] = [
  { id: "all", name: "All tennis", logoPath: "/icons/markets/tennis.svg" },
  { id: "atp", name: "ATP Tour", logoPath: "/icons/markets/atp-logo-small-v1.webp" },
  { id: "challenger", name: "Challenger", logoPath: "/icons/markets/challenger-tour.png", logo: "light" },
  { id: "ausopen", name: "Australian Open", logoPath: "/icons/markets/slams/australian-open.png" },
  { id: "rolandgarros", name: "Roland Garros", logoPath: "/icons/markets/slams/roland-garros.png" },
  { id: "wimbledon", name: "Wimbledon", logoPath: "/icons/markets/slams/wimbledon.png" },
  { id: "usopen", name: "US Open", logoPath: "/icons/markets/slams/us-open.png", logo: "light" },
  { id: "other", name: "Other tennis", logoPath: "/icons/markets/tennis.svg" },
];

export default function TennisTips({
  initialPendingBets = [],
  initialRecentBets = [],
  initialStats = [],
  initialProgressionRows = [],
}: TennisTipsClientProps) {
  const [activeCategory, setActiveCategory] = useState("all");
  const [pendingBets, setPendingBets] = useState<Bet[]>(initialPendingBets);
  const [recentBets, setRecentBets] = useState<Bet[]>(initialRecentBets);
  const [stats, setStats] = useState<CategoryStats[]>(initialStats);
  const [progressionRows, setProgressionRows] = useState<CategoryProgressionRow[]>(initialProgressionRows);
  const hasInitialPayload =
    initialPendingBets.length > 0 ||
    initialRecentBets.length > 0 ||
    initialStats.length > 0 ||
    initialProgressionRows.length > 0;
  const [loading, setLoading] = useState(!hasInitialPayload);
  const [showAllPending, setShowAllPending] = useState(false);
  const [recentShown, setRecentShown] = useState(10);

  const refreshInFlight = useRef(false);
  const lastRefreshStarted = useRef(0);

  const fetchData = useCallback(async () => {
    // A tab switch fires both focus and visibilitychange. Keep the displayed
    // record in place and avoid starting two requests.
    if (refreshInFlight.current || Date.now() - lastRefreshStarted.current < 1000) return;
    refreshInFlight.current = true;
    lastRefreshStarted.current = Date.now();

    try {
      const res = await fetch("/api/public-record?scope=tennis");
      const json = await res.json();
      if (!res.ok) throw new Error(json?.error || "Failed to load tennis record");

      setPendingBets(current => unchangedPublicRows(current, (json.pending ?? []) as Bet[]));
      setRecentBets(current => unchangedPublicRows(current, (json.recent ?? []) as Bet[]));
      setStats(current => unchangedPublicRows(current, (json.stats ?? []) as CategoryStats[]));
      setProgressionRows(current => unchangedPublicRows(current, (json.progression ?? []) as CategoryProgressionRow[]));
    } catch (error) {
      console.error("Error fetching tennis record:", error);
    } finally {
      refreshInFlight.current = false;
      setLoading(false);
    }
  }, []);

  // Fetch data on load
  useEffect(() => {
    const initialFetch = hasInitialPayload ? undefined : window.setTimeout(() => {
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
      if (initialFetch !== undefined) window.clearTimeout(initialFetch);
      window.removeEventListener("focus", handleFocus);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [fetchData, hasInitialPayload]);

  // Scroll to #picks when landing from homepage link (client-side nav doesn't scroll to hash)
  useEffect(() => {
    if (typeof window === "undefined" || window.location.hash !== "#picks" || loading) return;
    const el = document.getElementById("picks");
    if (!el) return;
    requestAnimationFrame(() => requestAnimationFrame(() => el.scrollIntoView({ behavior: "smooth", block: "start" })));
  }, [loading]);

  // Calculate stats for display
  const getStatsForCategory = (categoryId: string) => {
    if (categoryId === "all") {
      // For "All Tennis" - combine baseline + all live data
      const allStats = stats.filter(s => s.market === "tennis");

      const liveBets = allStats.reduce((sum, s) => sum + (s.total_bets || 0), 0);
      const liveProfit = allStats.reduce((sum, s) => sum + (Number(s.total_profit) || 0), 0);
      const liveWins = allStats.reduce((sum, s) => sum + (s.wins || 0), 0);
      const liveLosses = allStats.reduce((sum, s) => sum + (s.losses || 0), 0);
      const liveStake = allStats.reduce((sum, s) => sum + (Number(s.total_stake) || 0), 0) || liveBets;

      // Combine with baseline
      const totalBets = BASELINE_STATS.tennis.total_bets + liveBets;
      const totalProfit = BASELINE_STATS.tennis.total_profit + liveProfit;
      const totalWins = BASELINE_STATS.tennis.wins + liveWins;
      const totalLosses = BASELINE_STATS.tennis.losses + liveLosses;
      const totalStake = BASELINE_STATS.tennis.total_stake + liveStake;

      // Weighted avg by bet count (baseline + live)
      const baselineOddsWeight = Object.values(BASELINE_STATS.categoryBaselines.tennis).reduce(
        (sum, c) => sum + (c.avg_odds || 0) * (c.total_bets || 0), 0
      );
      const liveOddsWeight = allStats.reduce((sum, s) => sum + (Number(s.avg_odds) || 0) * (s.total_bets || 0), 0);
      const avgOdds = totalBets > 0 ? (baselineOddsWeight + liveOddsWeight) / totalBets : 0;

      return {
        total_bets: BASELINE_STATS.tennis.total_bets + settledRecordCount({ wins: liveWins, losses: liveLosses }),
        total_stake: totalStake,
        total_profit: totalProfit,
        roi: calculateROI(totalProfit, totalStake || 1),
        win_rate: calculateWinRate(totalWins, totalLosses),
        avg_odds: avgOdds,
      };
    }

    // For specific category - combine category baseline + live data for that category
    const categoryBaseline = BASELINE_STATS.categoryBaselines.tennis[categoryId as keyof typeof BASELINE_STATS.categoryBaselines.tennis];
    const catStats = stats.find(s => s.category === categoryId);

    if (!categoryBaseline) {
      // No baseline for this category, show only live data
      if (!catStats) {
        return { total_bets: 0, total_stake: 0, total_profit: 0, roi: 0, win_rate: 0, avg_odds: 0 };
      }
      const liveBets = catStats.total_bets || 0;
      const liveProfit = Number(catStats.total_profit) || 0;
      const liveWins = catStats.wins || 0;
      const liveLosses = catStats.losses || 0;
      const liveStake = Number(catStats.total_stake) || liveBets;
      return {
        total_bets: settledRecordCount(catStats),
        total_stake: liveStake,
        total_profit: liveProfit,
        roi: liveStake > 0 ? calculateROI(liveProfit, liveStake) : 0,
        win_rate: calculateWinRate(liveWins, liveLosses),
        avg_odds: Number(catStats.avg_odds) || 0,
      };
    }

    const liveBets = catStats?.total_bets || 0;
    const liveProfit = Number(catStats?.total_profit) || 0;
    const liveWins = catStats?.wins || 0;
    const liveLosses = catStats?.losses || 0;
    const liveStake = Number(catStats?.total_stake) || liveBets;
    const liveAvgOdds = Number(catStats?.avg_odds) || 0;

    // Combine category baseline + live data
    const totalBets = categoryBaseline.total_bets + liveBets;
    const totalProfit = categoryBaseline.total_profit + liveProfit;
    const totalWins = categoryBaseline.wins + liveWins;
    const totalLosses = categoryBaseline.losses + liveLosses;
    const totalStake = categoryBaseline.total_stake + liveStake;

    // Weighted avg odds (baseline + live); fallback to baseline when no live data
    const baselineOddsWeight = (categoryBaseline.avg_odds || 0) * (categoryBaseline.total_bets || 0);
    const liveOddsWeight = liveAvgOdds * liveBets;
    const avgOdds = totalBets > 0 ? (baselineOddsWeight + liveOddsWeight) / totalBets : (categoryBaseline.avg_odds || 0);

    return {
      total_bets: categoryBaseline.total_bets + settledRecordCount(catStats),
      total_stake: totalStake,
      total_profit: totalProfit,
      roi: calculateROI(totalProfit, totalStake || 1),
      win_rate: calculateWinRate(totalWins, totalLosses),
      avg_odds: avgOdds,
    };
  };

  const getArchiveStatsForCategory = (categoryId: string) => {
    if (categoryId === "all") return BASELINE_STATS.tennis;
    return BASELINE_STATS.categoryBaselines.tennis[categoryId] ?? null;
  };

  // Filter bets by category
  const filteredPending = activeCategory === "all"
    ? pendingBets
    : pendingBets.filter(b => b.category === activeCategory);

  const filteredRecent = activeCategory === "all"
    ? recentBets
    : recentBets.filter(b => b.category === activeCategory);

  const filteredProgressionRows = activeCategory === "all"
    ? progressionRows
    : progressionRows.filter((row) => normalizeBetCategory(row.category) === activeCategory);

  // Display limits: show 5 initially, or all if expanded
  const displayedPending = showAllPending ? filteredPending : filteredPending.slice(0, 5);
  const pickPlayers = [...new Map(displayedPending.flatMap((pick) => pick.tennisPlayers ?? []).map((player) => [player.href, player])).values()];
  const displayedRecent = filteredRecent.slice(0, recentShown);

  const activeName = categoryConfig.find(c => c.id === activeCategory)?.name || "All tennis";
  const currentStats = getStatsForCategory(activeCategory);
  const archiveStats = getArchiveStatsForCategory(activeCategory);

  return <div>
    <main id="main-content" className="site-container">
      <PageHeading title="Tennis Betting Tips" icon="tennis">
        <p>Free tips on ATP, Challenger and Grand Slam matches, each with the odds, the bookmaker and the stake. Won or lost, every one stays on the record.</p>
      </PageHeading>

      <LeaguePicker leagues={categoryConfig} value={activeCategory} onChange={setActiveCategory} stats={getStatsForCategory} label="Choose a tour or tournament" />

      <section id="picks" className={styles.section} aria-labelledby="picks-title">
        <h2 id="picks-title">Open tips</h2>
        <p>Odds as they were when we posted the tip. 1u is your normal stake.</p>
        {loading ? <p className={styles.empty} role="status">Loading the tips.</p>
          : filteredPending.length > 0 ? <div className={styles.card}>{displayedPending.map(tip => <TipRow key={tip.id} tip={tip} href={publicTipPath(tip)} match />)}</div>
          : <p className={styles.empty}><strong>No open tips{activeCategory === "all" ? "" : ` for ${activeName}`} right now</strong>We post tennis tips on this page only, so check back on match days.</p>}
        {filteredPending.length > 5 && <button type="button" className={styles.more} onClick={() => setShowAllPending(!showAllPending)}>{showAllPending ? "Show fewer" : `Show all ${filteredPending.length} tips`}</button>}
        <PlayerReturnsLinks className="mt-5" label="Players in these tips" players={pickPlayers} />
      </section>

      <RecordPanel name={activeName} stats={currentStats} rows={filteredProgressionRows} opening={archiveStats} />

      <section id="recent-results" className={styles.section} aria-labelledby="results-title">
        <h2 id="results-title">Latest results</h2>
        <p>Newest first. Open a tip to see its page.</p>
        {filteredRecent.length > 0 ? <div className={styles.card}>{displayedRecent.map(tip => <TipRow key={tip.id} tip={tip} href={publicTipPath(tip)} match />)}</div>
          : <p className={styles.empty}>No settled tips here yet.</p>}
        {filteredRecent.length > 10 && <button type="button" className={styles.more} onClick={() => setRecentShown(recentShown < filteredRecent.length ? recentShown + 50 : 10)}>
          {recentShown < filteredRecent.length ? <>Show {Math.min(50, filteredRecent.length - recentShown)} more <span>({filteredRecent.length - recentShown} left)</span></> : "Show fewer"}</button>}
      </section>

      <MonthTable scope="tennis" />

      <section id="how-to-use" className={styles.section} aria-labelledby="guide-title">
        <h2 id="guide-title">How to read a tennis tip</h2>
        <div className={styles.guide}>
          <div><h3>The bet</h3><p>“To win the match” is the match winner market, also called moneyline. A games handicap such as +3.5 is a different bet: games are added to the player’s total before the result is decided.</p></div>
          <div><h3>Aces and double faults</h3><p>In a “most aces” market with three outcomes, a tie is a bet of its own. It is not a refund on either player. Over and under bets depend on the exact line.</p></div>
          <div><h3>Retirements</h3><p>Bookmakers settle a retirement in different ways. Some need one completed set, some need the whole match. Check yours in our <Link href="/resources/tennis-retirement-rules" prefetch={false} className={styles.link}>retirement rules table</Link>.</p></div>
        </div>
      </section>

      <section className={styles.section}><PopularPlayers /></section>

      <RelatedLinks title="Useful next" links={[
        { href: "/tennis-matchday", title: "Tennis Matchday", description: "The next ATP and Challenger matches, with past meetings." },
        { href: "/tennis-matchup", title: "Tennis Matchup Lab", description: "Put two players side by side." },
        { href: "/track-record", title: "Track record", description: "Football and tennis together, with every month." },
        { href: "/resources/clay-season-tennis-model-caveats", title: "Betting on clay", description: "What changes when the season moves to clay." },
      ]} />
    </main>
    <Footer />
  </div>;
}
