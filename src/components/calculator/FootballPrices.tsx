"use client";

import { useState } from "react";
import Link from "next/link";
import type { DevigMethod } from "@/lib/calculator/math";
import { footballExpectedValue, footballFairPrices, type FootballMarket } from "@/lib/calculator/football";

const METHODS: { key: DevigMethod; label: string }[] = [
  { key: "proportional", label: "Proportional" }, { key: "shin", label: "Shin" }, { key: "oddsRatio", label: "Odds ratio" },
];
const MARKETS: { key: FootballMarket; label: string; short: string; detail: string }[] = [
  { key: "homeDraw", label: "Home or draw · 1X", short: "1X", detail: "Wins on home win or draw" },
  { key: "homeAway", label: "Either team wins · 12", short: "12", detail: "Loses if the match is drawn" },
  { key: "drawAway", label: "Draw or away · X2", short: "X2", detail: "Wins on draw or away win" },
  { key: "homeDnb", label: "Home · draw no bet", short: "Home DNB", detail: "Draw returns your stake" },
  { key: "awayDnb", label: "Away · draw no bet", short: "Away DNB", detail: "Draw returns your stake" },
];

export default function FootballPrices() {
  const [prices, setPrices] = useState(["1.95", "3.50", "4.20"]);
  const [method, setMethod] = useState<DevigMethod>("proportional");
  const [selection, setSelection] = useState<FootballMarket>("homeDnb");
  const [offered, setOffered] = useState("1.50");
  const result = footballFairPrices(prices.map(Number), method);
  const chosen = result?.markets[selection];
  const offeredNumber = Number(offered);
  const ev = chosen && Number.isFinite(offeredNumber) && offeredNumber > 1 && offeredNumber <= 1000 ? footballExpectedValue(chosen, offeredNumber) * 100 : null;
  return <div className="calc-panel football-price-tool">
    <div className="football-price-layout">
      <div>
        <fieldset className="football-inputs"><legend>1. Enter the 1X2 odds</legend>{["Home win", "Draw", "Away win"].map((label, i) => <label key={label} className="calc-field"><span className="calc-field-label">{label} odds</span><input className="calc-text-input" type="number" inputMode="decimal" min="1.001" max="1000" step="any" value={prices[i]} onChange={event => setPrices(prices.map((price, j) => j === i ? event.target.value : price))} /><small>{Number(prices[i]) > 1 && Number(prices[i]) <= 1000 ? `${(100 / Number(prices[i])).toFixed(2)}% before the margin comes out` : "Enter decimal odds above 1.00, up to 1,000"}</small></label>)}</fieldset>
        <fieldset className="football-methods"><legend>2. How to take out the margin</legend><div className="calc-chip-row">{METHODS.map(entry => <button key={entry.key} type="button" className={`calc-chip${method === entry.key ? " is-active" : ""}`} aria-pressed={method === entry.key} onClick={() => setMethod(entry.key)}>{entry.label}</button>)}</div><p className="calc-note">Leave it on Proportional if you are not sure. <Link href="/calculator/no-vig" className="calc-link">What the methods do</Link></p></fieldset>
      </div>
      <section className="football-price-results" aria-labelledby="football-prices-title" aria-live="polite">
        <h3 id="football-prices-title">Fair odds</h3>
        {result ? <>
          <div className="football-probabilities">{["Home", "Draw", "Away"].map((label, i) => <div key={label}><span>{label}</span><strong>{(result.probabilities[i] * 100).toFixed(1)}%</strong></div>)}</div>
          <p className="calc-note">Bookmaker margin in these odds: {result.overround.toFixed(2)}%</p>
          {result.overround < -0.001 && <p className="calc-alert">These odds add up to less than 100%, which a normal bookmaker never offers. Check they are from the same match and bookmaker.</p>}
          <dl className="football-fair-list">{MARKETS.map(market => <div key={market.key}><dt>{market.label}<small>{market.detail}</small></dt><dd>{result.markets[market.key].fairOdds.toFixed(3)}</dd></div>)}</dl>
        </> : <p className="calc-alert" role="status">Enter all three odds to see the fair odds.</p>}
      </section>
    </div>
    <section className="calc-subcard football-value" aria-labelledby="football-value-title"><h3 id="football-value-title">3. Are the odds you can get any good?</h3><div className="football-value-inputs"><label className="calc-field"><span className="calc-field-label">Bet</span><select className="calc-text-input" value={selection} onChange={event => setSelection(event.target.value as FootballMarket)}>{MARKETS.map(market => <option key={market.key} value={market.key}>{market.label}</option>)}</select></label><label className="calc-field"><span className="calc-field-label">Odds you can get</span><input className="calc-text-input" type="number" min="1.001" max="1000" step="any" inputMode="decimal" value={offered} onChange={event => setOffered(event.target.value)} /></label></div>
      <div className="football-value-output" aria-live="polite"><div><span>Fair odds</span><strong>{chosen ? chosen.fairOdds.toFixed(3) : "—"}</strong></div><div><span>Average result per £10</span><strong>{ev === null ? "—" : `${ev >= 0 ? "+" : "−"}£${Math.abs(ev / 10).toFixed(2)}`}</strong></div><div><span>Value</span><strong className={ev !== null && ev > 0 ? "gain" : ev !== null && ev < 0 ? "loss" : ""}>{ev === null ? "—" : `${ev > 0 ? "+" : ""}${ev.toFixed(2)}%`}</strong></div></div>
      <p className="calc-note">{chosen?.refund ? `The draw (${(chosen.refund * 100).toFixed(1)}% of the time) gives your stake back. ` : ""}This is an average over many bets, and it is only as good as the 1X2 odds above.</p>
    </section>
  </div>;
}
