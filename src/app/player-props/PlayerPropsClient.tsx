"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PropsAlertsCta from "@/components/PropsAlertsCta";
import RelatedLinks from "@/components/RelatedLinks";
import LeaguePicker, { type League } from "@/components/tips/LeaguePicker";
import { OpenMatchTips, SettledMatchTips } from "@/components/tips/MatchTips";
import MonthTable from "@/components/tips/MonthTable";
import PropRecord from "@/components/tips/PropRecord";
import RecordPanel from "@/components/tips/RecordPanel";
import styles from "@/components/tips/tips.module.css";
import { BASELINE_STATS, calculateROI, calculateWinRate } from "@/lib/baseline";
import { getDisplayBetCategory, normalizeBetCategory } from "@/lib/bet-category";
import type { CategoryProgressionRow } from "@/lib/profit-progression";
import { settledRecordCount } from "@/lib/settled-record-count";
import { Bet, CategoryStats } from "@/lib/supabase";
import { unchangedPublicRows } from "@/lib/unchanged-public-rows";

type PlayerPropsClientProps = {
  initialPendingBets?: Bet[];
  initialRecentBets?: Bet[];
  initialStats?: CategoryStats[];
  initialProgressionRows?: CategoryProgressionRow[];
};

const leagueConfig: League[] = [
  { id: "all", name: "All leagues", logoPath: "/icons/markets/all-football-leagues.svg" },
  { id: "pl", name: "Premier League", logoPath: "/league-logos/epl.png", logo: "light" },
  { id: "seriea", name: "Serie A", logoPath: "/league-logos/serie-a.png", logo: "light" },
  { id: "laliga", name: "La Liga", logoPath: "/league-logos/la-liga.png", logo: "light" },
  { id: "bundesliga", name: "Bundesliga", logoPath: "/league-logos/bundesliga.png", logo: "light" },
  { id: "ligue1", name: "Ligue 1", logoPath: "/league-logos/ligue-1.png", logo: "light" },
  { id: "ucl", name: "Champions League", logoPath: "/icons/markets/ucl-official.svg", logo: "invert" },
  { id: "worldcup", name: "World Cup", logoPath: "/world-cup-trophy.svg" },
  { id: "other", name: "Other competitions", logoPath: "/icons/markets/other-football-competitions.svg" },
];

export default function PlayerProps({
  initialPendingBets = [],
  initialRecentBets = [],
  initialStats = [],
  initialProgressionRows = [],
}: PlayerPropsClientProps) {
  const [activeLeague, setActiveLeague] = useState("all");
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

  const refreshInFlight = useRef(false);
  const lastRefreshStarted = useRef(0);

  const fetchData = useCallback(async () => {
    // A tab switch fires both focus and visibilitychange. Keep the displayed
    // record in place and avoid starting two requests.
    if (refreshInFlight.current || Date.now() - lastRefreshStarted.current < 1000) return;
    refreshInFlight.current = true;
    lastRefreshStarted.current = Date.now();

    try {
      const res = await fetch("/api/public-record?scope=props");
      const json = await res.json();
      if (!res.ok) throw new Error(json?.error || "Failed to load player props record");

      setPendingBets(current => unchangedPublicRows(current, (json.pending ?? []) as Bet[]));
      setRecentBets(current => unchangedPublicRows(current, (json.recent ?? []) as Bet[]));
      setStats(current => unchangedPublicRows(current, (json.stats ?? []) as CategoryStats[]));
      setProgressionRows(current => unchangedPublicRows(current, (json.progression ?? []) as CategoryProgressionRow[]));
    } catch (error) {
      console.error("Error fetching player props record:", error);
    } finally {
      refreshInFlight.current = false;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const initialFetch = window.setTimeout(() => {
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
    const refreshTimer = window.setInterval(handleVisibility, 5 * 60 * 1000);
    window.addEventListener("focus", handleFocus);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      window.clearTimeout(initialFetch);
      window.clearInterval(refreshTimer);
      window.removeEventListener("focus", handleFocus);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [fetchData]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const competition = new URLSearchParams(window.location.search).get("comp");
    if (competition === "worldcup") setActiveLeague("worldcup");
  }, []);

  // Client-side navigation does not reliably scroll after the record payload hydrates.
  useEffect(() => {
    if (typeof window === "undefined" || loading) return;
    const targetId = window.location.hash === "#picks"
      ? "picks"
      : window.location.hash === "#prop-performance"
        ? "prop-performance"
        : window.location.hash === "#competition-record"
        ? "competition-record"
        : null;
    if (!targetId) return;
    const el = document.getElementById(targetId);
    if (!el) return;
    requestAnimationFrame(() => requestAnimationFrame(() => el.scrollIntoView({ behavior: "smooth", block: "start" })));
  }, [loading]);

  const getStatsForLeague = (leagueId: string) => {
    if (leagueId === "all") {
      // For "All Leagues" - combine baseline + all live data
      const allStats = stats.filter(s => s.market === "props");

      const liveBets = allStats.reduce((sum, s) => sum + (s.total_bets || 0), 0);
      const liveProfit = allStats.reduce((sum, s) => sum + (Number(s.total_profit) || 0), 0);
      const liveWins = allStats.reduce((sum, s) => sum + (s.wins || 0), 0);
      const liveLosses = allStats.reduce((sum, s) => sum + (s.losses || 0), 0);
      // Use actual stake from DB (won+lost); fallback to bet count for legacy/no settled
      const liveStake = allStats.reduce((sum, s) => sum + (Number(s.total_stake) || 0), 0) || liveBets;

      // Combine with baseline
      const totalBets = BASELINE_STATS.props.total_bets + liveBets;
      const totalProfit = BASELINE_STATS.props.total_profit + liveProfit;
      const totalWins = BASELINE_STATS.props.wins + liveWins;
      const totalLosses = BASELINE_STATS.props.losses + liveLosses;
      const totalStake = BASELINE_STATS.props.total_stake + liveStake;

      // Weighted avg by bet count (baseline + live)
      const baselineOddsWeight = Object.values(BASELINE_STATS.categoryBaselines.props).reduce(
        (sum, c) => sum + (c.avg_odds || 0) * (c.total_bets || 0), 0
      );
      const liveOddsWeight = allStats.reduce((sum, s) => sum + (Number(s.avg_odds) || 0) * (s.total_bets || 0), 0);
      const avgOdds = totalBets > 0 ? (baselineOddsWeight + liveOddsWeight) / totalBets : 0;

      return {
        total_bets: BASELINE_STATS.props.total_bets + settledRecordCount({ wins: liveWins, losses: liveLosses }),
        total_stake: totalStake,
        total_profit: totalProfit,
        roi: calculateROI(totalProfit, totalStake || 1),
        win_rate: calculateWinRate(totalWins, totalLosses),
        avg_odds: avgOdds,
      };
    }

    // For specific league - combine category baseline + live data for that category
    const categoryBaseline = BASELINE_STATS.categoryBaselines.props[leagueId as keyof typeof BASELINE_STATS.categoryBaselines.props];
    const categoryRows = stats.filter((s) => normalizeBetCategory(s.category) === leagueId);
    const leagueStats = categoryRows.length > 0
      ? {
          total_bets: categoryRows.reduce((sum, s) => sum + (s.total_bets || 0), 0),
          wins: categoryRows.reduce((sum, s) => sum + (s.wins || 0), 0),
          losses: categoryRows.reduce((sum, s) => sum + (s.losses || 0), 0),
          total_profit: categoryRows.reduce((sum, s) => sum + (Number(s.total_profit) || 0), 0),
          total_stake: categoryRows.reduce((sum, s) => sum + (Number(s.total_stake) || 0), 0),
          avg_odds: (() => {
            const bets = categoryRows.reduce((sum, s) => sum + (s.total_bets || 0), 0);
            const weighted = categoryRows.reduce((sum, s) => sum + (Number(s.avg_odds) || 0) * (s.total_bets || 0), 0);
            return bets > 0 ? weighted / bets : 0;
          })(),
        }
      : undefined;

    if (!categoryBaseline) {
      // No baseline for this category, show only live data
      if (!leagueStats) {
        return { total_bets: 0, total_stake: 0, total_profit: 0, roi: 0, win_rate: 0, avg_odds: 0 };
      }
      const liveBets = leagueStats.total_bets || 0;
      const liveProfit = Number(leagueStats.total_profit) || 0;
      const liveWins = leagueStats.wins || 0;
      const liveLosses = leagueStats.losses || 0;
      const liveStake = Number(leagueStats.total_stake) || liveBets;
      return {
        total_bets: settledRecordCount(leagueStats),
        total_stake: liveStake,
        total_profit: liveProfit,
        roi: liveStake > 0 ? calculateROI(liveProfit, liveStake) : 0,
        win_rate: calculateWinRate(liveWins, liveLosses),
        avg_odds: Number(leagueStats.avg_odds) || 0,
      };
    }

    const liveBets = leagueStats?.total_bets || 0;
    const liveProfit = Number(leagueStats?.total_profit) || 0;
    const liveWins = leagueStats?.wins || 0;
    const liveLosses = leagueStats?.losses || 0;
    const liveStake = Number(leagueStats?.total_stake) || liveBets;
    const liveAvgOdds = Number(leagueStats?.avg_odds) || 0;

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
      total_bets: categoryBaseline.total_bets + settledRecordCount(leagueStats),
      total_stake: totalStake,
      total_profit: totalProfit,
      roi: calculateROI(totalProfit, totalStake || 1),
      win_rate: calculateWinRate(totalWins, totalLosses),
      avg_odds: avgOdds,
    };
  };

  const getArchiveStatsForLeague = (leagueId: string) => {
    if (leagueId === "all") return BASELINE_STATS.props;
    return BASELINE_STATS.categoryBaselines.props[leagueId] ?? null;
  };

  const categoryForBet = (bet: Bet) => getDisplayBetCategory({ market: bet.market, category: bet.category, event: bet.event });
  const filteredPending = activeLeague === "all" ? pendingBets : pendingBets.filter(b => categoryForBet(b) === activeLeague);
  const filteredRecent = activeLeague === "all" ? recentBets : recentBets.filter(b => categoryForBet(b) === activeLeague);
  const filteredProgressionRows =
    activeLeague === "all" ? progressionRows : progressionRows.filter((row) => normalizeBetCategory(row.category) === activeLeague);

  const activeName = leagueConfig.find(l => l.id === activeLeague)?.name || "All leagues";
  const currentStats = getStatsForLeague(activeLeague);
  const archiveStats = getArchiveStatsForLeague(activeLeague);

  return <div>
    <main id="main-content" className="site-container">
      <PageHeading title="Football Player Props Betting Tips" icon="football">
        <p>Free tips on shots, tackles, fouls, cards and goalkeeper saves, each with the odds, the bookmaker and the stake. Won or lost, every one stays on the record.</p>
      </PageHeading>

      <LeaguePicker leagues={leagueConfig} value={activeLeague} onChange={setActiveLeague} stats={getStatsForLeague} label="Choose a league" />

      <section id="picks" className={styles.section} aria-labelledby="picks-title">
        <h2 id="picks-title">Open tips</h2>
        <p>Odds as they were when we posted the tip. 1u is your normal stake. If a player does not start, the tip is void: <a href="#not-starting" className={styles.link}>what to do with your bet</a>.</p>
        {loading ? <p className={styles.empty} role="status">Loading the tips.</p>
          : filteredPending.length > 0 ? <OpenMatchTips bets={filteredPending} />
          : <p className={styles.empty}><strong>No open tips{activeLeague === "all" ? "" : ` for ${activeName}`} right now</strong>New ones appear here as soon as we post them.</p>}
        <PropsAlertsCta source="player_props_alerts" className="mt-4" />
      </section>

      <RecordPanel name={activeName} stats={currentStats} rows={filteredProgressionRows} opening={archiveStats} />
      <PropRecord rows={filteredProgressionRows} pending={filteredPending} league={activeName} />

      <section id="recent-results" className={styles.section} aria-labelledby="results-title">
        <h2 id="results-title">Latest results</h2>
        <p>Newest first, one line per match. Open a match to see its tips.{recentBets.length >= 500 ? " This list holds our last 500 settled tips. The record above counts them all." : ""}</p>
        {filteredRecent.length > 0 ? <SettledMatchTips key={activeLeague} bets={filteredRecent} /> : <p className={styles.empty}>No settled tips here yet.</p>}
      </section>

      <MonthTable scope="props" />

      <section id="how-to-use" className={styles.section} aria-labelledby="guide-title">
        <h2 id="guide-title">How to read a player prop tip</h2>
        <div className={styles.guide}>
          <div><h3>The line</h3><p>A player prop is a bet on one player’s numbers in a match. Over 1.5 shots needs two or more. Over 3.5 saves needs four or more. Shots and shots on target are different bets.</p></div>
          <div><h3>The odds</h3><p>The price matters as much as the player. If your bookmaker now offers less than we posted, the same bet is worth less, and it can stop being worth it at all.</p></div>
          <div><h3>The record</h3><p>ROI is profit divided by the units staked. Look at the number of bets first: 20 good results can be luck, 500 tell you much more.</p></div>
          <div id="not-starting" className={styles.full}><h3>If the player does not start</h3><p>We count the tip as void: no win and no loss, even if he comes on later. Many bookmakers refund the bet too, but not all of them do, so read the rule before you bet. If yours lets the bet stand, check the line-ups, usually out 60 to 75 minutes before kick-off, and cash out before the match starts if you can.</p></div>
        </div>
      </section>

      <RelatedLinks title="Useful next" links={[
        { href: "/track-record", title: "Track record", description: "Football and tennis together, with every month." },
        { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." },
        { href: "/football-atlas", title: "Club returns", description: "What backing each club has paid." },
        { href: "/the-edge", title: "How we work", description: "How a bet gets picked, tool by tool." },
      ]} />
    </main>
    <Footer />
  </div>;
}
