import { americanToDecimal, decimalToAmerican, decimalToFractional, devig, fractionalToDecimal, type DevigMethod, type OddsFormat } from "./math";

export type FootballMarket = "homeDraw" | "homeAway" | "drawAway" | "homeDnb" | "awayDnb";
export type FootballPrice = { win: number; refund: number; lose: number; fairOdds: number };

/** Full-time 1X2 probabilities, then settlement-aware fair prices. No archived quotes are created. */
export function footballFairPrices(prices: number[], method: DevigMethod = "proportional") {
  if (prices.length !== 3 || prices.some(price => !Number.isFinite(price) || price <= 1 || price > 1000)) return null;
  const probabilities = devig(prices, method).probabilities;
  if (probabilities.some(p => !Number.isFinite(p) || p <= 0 || p >= 1)) return null;
  const [home, draw, away] = probabilities;
  const market = (win: number, refund: number, lose: number): FootballPrice => ({ win, refund, lose, fairOdds: (win + lose) / win });
  const markets: Record<FootballMarket, FootballPrice> = {
    homeDraw: market(home + draw, 0, away),
    homeAway: market(home + away, 0, draw),
    drawAway: market(draw + away, 0, home),
    homeDnb: market(home, draw, away),
    awayDnb: market(away, draw, home),
  };
  return { probabilities, markets, overround: (prices.reduce((sum, price) => sum + 1 / price, 0) - 1) * 100 };
}

/** Net expectation per unit originally staked; a refunded draw earns zero. */
export function footballExpectedValue(market: FootballPrice, offered: number) {
  return market.win * (offered - 1) - market.lose;
}

/** Decimal, fractional ("6/4", "evens") or American ("+150", "-200") text to decimal odds. A slash or a plus sign is clear whatever the setting. */
export function readOdds(text: string, format: OddsFormat): number | null {
  const value = text.trim().replace(/[−–]/g, "-").replace(/\s+/g, "").toLowerCase();
  let odds: number;
  if (value === "evens" || value === "evs") odds = 2;
  else if (/^\d+(\.\d+)?\/\d+(\.\d+)?$/.test(value)) odds = fractionalToDecimal(value);
  else if (/^\+\d+$/.test(value) || (format === "american" && /^-?\d+$/.test(value))) odds = Math.abs(Number(value)) < 100 ? 0 : americanToDecimal(Number(value));
  else if (format !== "american" && /^\d+([.,]\d*)?$/.test(value)) odds = Number(value.replace(",", ".")) + (format === "fractional" ? 1 : 0);
  else return null;
  return Number.isFinite(odds) && odds > 1 && odds <= 1000 ? odds : null;
}

export function showOdds(odds: number, format: OddsFormat): string {
  if (format === "fractional") return decimalToFractional(odds);
  if (format === "american") { const value = decimalToAmerican(odds); return value > 0 ? `+${value}` : `−${Math.abs(value)}`; }
  return odds.toFixed(2);
}

/** 0 = home, 1 = draw, 2 = away. */
export type Side = 0 | 1 | 2;
const SPLITS: Record<FootballMarket, { sides: [Side, Side]; refund: boolean }> = {
  homeDraw: { sides: [0, 1], refund: false }, homeAway: { sides: [0, 2], refund: false }, drawAway: { sides: [1, 2], refund: false },
  homeDnb: { sides: [0, 1], refund: true }, awayDnb: { sides: [2, 1], refund: true },
};

/** The same bet made by splitting one stake over the 1X2 odds. Null when it cannot return more than the stake. */
export function splitBet(prices: number[], market: FootballMarket, stake: number): { odds: number; parts: { side: Side; stake: number }[] } | null {
  if (!Number.isFinite(stake) || stake <= 0) return null;
  const { sides: [first, second], refund } = SPLITS[market], a = prices[first], b = prices[second];
  // Draw no bet: enough on the draw to get the whole stake back, the rest on the team.
  const share = refund ? 1 - 1 / b : b / (a + b), odds = a * share;
  if (!(odds > 1)) return null;
  const main = Math.round(stake * share * 100) / 100;
  return { odds, parts: [{ side: first, stake: main }, { side: second, stake: Math.round((stake - main) * 100) / 100 }] };
}

export type Verdict = "split-better" | "offer-good" | "offer-low";
export function footballVerdict(offered: number, fair: number, split: number | null): Verdict {
  if (split !== null && split > offered) return "split-better";
  return offered > fair ? "offer-good" : "offer-low";
}

/** Odds carried after the #, so a link from a match never makes a second address for Google. */
export const oddsHash = (odds: number[]) => `#odds=${odds.map(price => Number(price.toFixed(2))).join(",")}`;
export function oddsFromHash(hash: string): number[] | null {
  const match = /^#odds=([\d.]+),([\d.]+),([\d.]+)$/.exec(hash);
  const odds = match?.slice(1).map(Number);
  return odds?.every(price => Number.isFinite(price) && price > 1 && price <= 1000) ? odds : null;
}
