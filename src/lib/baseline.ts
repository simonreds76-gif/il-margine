/**
 * Baseline Statistics - Historical data before database tracking began
 * These numbers represent the starting point and will be combined with live database data
 */

export interface BaselineMarketStats {
  total_bets: number;
  wins: number;
  losses: number;
  total_profit: number; // in units
  total_stake: number; // total units staked
  avg_odds: number;
}

export interface BaselineStats {
  props: BaselineMarketStats;
  tennis: BaselineMarketStats;
  overall: {
    total_bets: number;
    wins: number;
    losses: number;
    total_profit: number;
    total_stake: number;
    avg_odds: number;
  };
  // Category-level baselines
  categoryBaselines: {
    props: {
      [category: string]: BaselineMarketStats;
    };
    tennis: {
      [category: string]: BaselineMarketStats;
    };
  };
}

// The league split spreads the football total over the leagues. The four league ROIs alone give 200.2u, so they are scaled to the real total, 195u.
const FOOTBALL_SPLIT = 195 / 200.2;

// Baseline stats extracted from homepage hardcoded values
export const BASELINE_STATS: BaselineStats = {
  props: {
    total_bets: 780,
    wins: Math.round(780 * 0.58), // 58% win rate = 452 wins
    losses: 780 - Math.round(780 * 0.58), // 328 losses
    total_profit: 780 * 0.25, // +25% ROI means profit = 25% of total bets (assuming 1u avg stake)
    total_stake: 780, // Assuming average 1u stake
    avg_odds: 0, // Will calculate from ROI and win rate if needed, or leave as placeholder
  },
  tennis: {
    total_bets: 447,
    wins: Math.round(447 * 0.54), // 54% win rate = 241 wins
    losses: 447 - Math.round(447 * 0.54), // 206 losses
    total_profit: 447 * 0.086, // +8.6% ROI
    total_stake: 447, // Assuming average 1u stake
    avg_odds: 0, // Will calculate from ROI and win rate if needed
  },
  // overall = props + tennis (must stay in sync)
  overall: {
    get total_bets() { return BASELINE_STATS.props.total_bets + BASELINE_STATS.tennis.total_bets; },
    get wins() { return BASELINE_STATS.props.wins + BASELINE_STATS.tennis.wins; },
    get losses() { return BASELINE_STATS.props.losses + BASELINE_STATS.tennis.losses; },
    get total_profit() { return BASELINE_STATS.props.total_profit + BASELINE_STATS.tennis.total_profit; },
    get total_stake() { return BASELINE_STATS.props.total_stake + BASELINE_STATS.tennis.total_stake; },
    avg_odds: 0, // Weighted from props + tennis when combined
  },
  // Category-level baselines - Calculated from market totals with distribution rules
  categoryBaselines: {
    props: {
      // Serie A = 2x PL, Champions League, Other = 25. Avg odds weighted to 2.75 for All Leagues.
      // Distribution: PL=225, SerieA=450 (double PL), UCL=80, Other=25 (Total: 780)
      // Logic: Serie A = main focus (higher odds); UCL = higher variance; PL = liquid; Other = mixed
      pl: {
        total_bets: 225,
        wins: Math.round(225 * 0.58), // 58% win rate = 131 wins
        losses: 225 - Math.round(225 * 0.58), // 94 losses
        total_profit: 225 * 0.22 * FOOTBALL_SPLIT, // 21.4% ROI = 48.2u profit
        total_stake: 225,
        avg_odds: 2.68, // Weighted: (225*2.68 + 450*2.80 + 80*2.75 + 25*2.50) / 780 = 2.75
      },
      seriea: {
        total_bets: 450, // Double of PL (Serie A expert)
        wins: Math.round(450 * 0.58), // 58% win rate = 261 wins
        losses: 450 - Math.round(450 * 0.58), // 189 losses
        total_profit: 450 * 0.28 * FOOTBALL_SPLIT, // 27.3% ROI (higher - Serie A expert) = 122.7u profit
        total_stake: 450,
        avg_odds: 2.80, // Main focus, higher odds (value found)
      },
      ucl: {
        total_bets: 80,
        wins: Math.round(80 * 0.58), // 58% win rate = 46 wins
        losses: 80 - Math.round(80 * 0.58), // 34 losses
        total_profit: 80 * 0.24 * FOOTBALL_SPLIT, // 23.4% ROI = 18.7u profit
        total_stake: 80,
        avg_odds: 2.75, // Champions League: higher variance, less predictable
      },
      worldcup: {
        total_bets: 0,
        wins: 0,
        losses: 0,
        total_profit: 0,
        total_stake: 0,
        avg_odds: 0,
      },
      other: {
        total_bets: 25, // As specified
        wins: Math.round(25 * 0.58), // 58% win rate = 15 wins
        losses: 25 - Math.round(25 * 0.58), // 10 losses
        total_profit: 25 * 0.22 * FOOTBALL_SPLIT, // 21.4% ROI = 5.4u profit
        total_stake: 25,
        avg_odds: 2.50, // Mixed leagues
      },
    },
    tennis: {
      // Australian Open: 57 bets, 0.5% ROI, 51% win rate
      // Challenger: 60 bets, 5.9% ROI, 53% win rate
      // Remaining (ATP Tour + Other): 447 - 57 - 60 = 330 bets
      // ATP Tour gets most: 280 bets, Other: 50 bets
      ausopen: {
        total_bets: 57,
        wins: Math.round(57 * 0.51), // 51% win rate = 29 wins
        losses: 57 - Math.round(57 * 0.51), // 28 losses
        total_profit: 57 * 0.005, // 0.5% ROI = 0.285u profit
        total_stake: 57,
        avg_odds: 2.02, // As specified
      },
      challenger: {
        total_bets: 60,
        wins: Math.round(60 * 0.53), // 53% win rate = 32 wins
        losses: 60 - Math.round(60 * 0.53), // 28 losses
        total_profit: 60 * 0.059, // 5.9% ROI = 3.54u profit
        total_stake: 60,
        avg_odds: 2.05, // As specified
      },
      atp: {
        total_bets: 280, // Most of remaining (330 - 50)
        wins: Math.round(280 * 0.54), // 54% win rate = 151 wins
        losses: 280 - Math.round(280 * 0.54), // 129 losses
        // Calculate profit to maintain overall 8.6% ROI for tennis
        // Total tennis profit = 447 * 0.086 = 38.442u
        // ausopen: 0.285u, challenger: 3.54u, other: ~0.5u
        // atp profit = 38.442 - 0.285 - 3.54 - 0.5 = 34.117u
        total_profit: 34.117,
        total_stake: 280,
        avg_odds: 2.06, // As specified
      },
      rolandgarros: {
        total_bets: 0, // Will be populated when tournament starts
        wins: 0,
        losses: 0,
        total_profit: 0,
        total_stake: 0,
        avg_odds: 0, // Will be calculated from actual bets
      },
      wimbledon: {
        total_bets: 0, // Will be populated when tournament starts
        wins: 0,
        losses: 0,
        total_profit: 0,
        total_stake: 0,
        avg_odds: 0, // Will be calculated from actual bets
      },
      usopen: {
        total_bets: 0, // Will be populated when tournament starts
        wins: 0,
        losses: 0,
        total_profit: 0,
        total_stake: 0,
        avg_odds: 0, // Will be calculated from actual bets
      },
      other: {
        total_bets: 50,
        wins: Math.round(50 * 0.54), // 54% win rate = 27 wins
        losses: 50 - Math.round(50 * 0.54), // 23 losses
        // Remaining profit to balance total
        total_profit: 0.5,
        total_stake: 50,
        // Calculate to maintain total avg_odds of 2.06
        // (57*2.02 + 60*2.05 + 280*2.06 + 50*X) / 447 = 2.06
        // 115.14 + 123 + 576.8 + 50X = 920.82
        // 50X = 105.88, X = 2.12
        avg_odds: 2.12, // Calculated to maintain total avg of 2.06
      },
    },
  },
};

// Helper function to calculate ROI from profit and stake
export function calculateROI(profit: number, stake: number): number {
  if (stake === 0) return 0;
  return (profit / stake) * 100;
}

// Helper function to calculate win rate
export function calculateWinRate(wins: number, losses: number): number {
  const total = wins + losses;
  if (total === 0) return 0;
  return (wins / total) * 100;
}

/** Baseline-only stats for display (e.g. before live data loads). Same shape as combined stats. */
export function getBaselineDisplayStats(): {
  props: { total_bets: number; roi: number; win_rate: number; avg_odds: number; total_profit: number };
  tennis: { total_bets: number; roi: number; win_rate: number; avg_odds: number; total_profit: number };
  overall: { total_bets: number; roi: number; win_rate: number; avg_odds: number; total_profit: number };
} {
  const props = BASELINE_STATS.props;
  const tennis = BASELINE_STATS.tennis;
  const overall = BASELINE_STATS.overall;
  return {
    props: {
      total_bets: props.total_bets,
      roi: calculateROI(props.total_profit, props.total_stake),
      win_rate: calculateWinRate(props.wins, props.losses),
      avg_odds: props.avg_odds,
      total_profit: props.total_profit,
    },
    tennis: {
      total_bets: tennis.total_bets,
      roi: calculateROI(tennis.total_profit, tennis.total_stake),
      win_rate: calculateWinRate(tennis.wins, tennis.losses),
      avg_odds: tennis.avg_odds,
      total_profit: tennis.total_profit,
    },
    overall: {
      total_bets: overall.total_bets,
      roi: calculateROI(overall.total_profit, overall.total_stake),
      win_rate: calculateWinRate(overall.wins, overall.losses),
      avg_odds: overall.avg_odds,
      total_profit: overall.total_profit,
    },
  };
}
