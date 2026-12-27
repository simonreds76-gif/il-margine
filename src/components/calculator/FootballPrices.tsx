"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { DevigMethod, OddsFormat } from "@/lib/calculator/math";
import { footballExpectedValue, footballFairPrices, footballVerdict, oddsFromHash, readOdds, showOdds, splitBet, type FootballMarket } from "@/lib/calculator/football";

const METHODS: { key: DevigMethod; label: string }[] = [
  { key: "proportional", label: "Proportional" }, { key: "shin", label: "Shin" }, { key: "oddsRatio", label: "Odds ratio" },
];
const FORMATS: { key: OddsFormat; label: string; example: string }[] = [
  { key: "decimal", label: "Decimal", example: "2.50" }, { key: "fractional", label: "Fractional", example: "6/4" }, { key: "american", label: "American", example: "+150" },
];
const RESULTS = ["Home win", "Draw", "Away win"], SIDES = ["home", "the draw", "away"];
const GROUPS: { title: string; note: string; markets: { key: FootballMarket; label: string; name: string; detail: string }[] }[] = [
  { title: "Double chance", note: "Two results win", markets: [
    { key: "homeDraw", label: "Home or draw (1X)", name: "home or draw", detail: "Loses if the away team wins" },
    { key: "homeAway", label: "Either team (12)", name: "either team to win", detail: "Loses on a draw" },
    { key: "drawAway", label: "Draw or away (X2)", name: "draw or away", detail: "Loses if the home team wins" },
  ] },
  { title: "Draw no bet", note: "A draw gives your stake back", markets: [
    { key: "homeDnb", label: "Home, draw no bet", name: "home, draw no bet", detail: "Loses if the away team wins" },
    { key: "awayDnb", label: "Away, draw no bet", name: "away, draw no bet", detail: "Loses if the home team wins" },
  ] },
];
const ALL = GROUPS.flatMap(group => group.markets);
const pounds = (value: number) => `£${value.toFixed(2)}`;

export default function FootballPrices() {
  const [format, setFormat] = useState<OddsFormat>("decimal");
  const [prices, setPrices] = useState(["1.95", "3.50", "4.20"]);
  const [method, setMethod] = useState<DevigMethod>("proportional");
  const [selection, setSelection] = useState<FootballMarket>("homeDnb");
  const [offered, setOffered] = useState("1.42");
  const [stake, setStake] = useState("10");
  // A match on Football Matchday can hand over its three odds after the #.
  useEffect(() => {
    const read = () => { const odds = oddsFromHash(window.location.hash); if (odds) { setFormat("decimal"); setPrices(odds.map(price => price.toFixed(2))); setOffered(""); } };
    read(); window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  const odds = prices.map(price => readOdds(price, format)), complete = odds.every(price => price !== null) ? odds as number[] : null;
  const result = complete && footballFairPrices(complete, method);
  const chosen = result?.markets[selection], bet = ALL.find(market => market.key === selection)!;
  const offer = readOdds(offered, format), money = Number(stake.replace(",", ".")), stakeOk = Number.isFinite(money) && money > 0 && money <= 100000;
  const split = complete && stakeOk ? splitBet(complete, selection, money) : null;
  const verdict = chosen && offer ? footballVerdict(offer, chosen.fairOdds, split?.odds ?? null) : null;
  // The verdict talks about whichever of the two pays more.
  const best = verdict === "split-better" && split ? split.odds : offer, value = chosen && best ? footballExpectedValue(chosen, best) * 100 : null;
  const example = FORMATS.find(entry => entry.key === format)!.example;

  function changeFormat(next: OddsFormat) {
    const convert = (text: string) => { const price = readOdds(text, format); return price ? showOdds(price, next).replace("−", "-") : text; };
    setPrices(prices.map(convert)); setOffered(convert(offered)); setFormat(next);
  }
  function pick(next: FootballMarket) { if (next !== selection) { setSelection(next); setOffered(""); } }

  return <div className="calc-panel football-price-tool">
    <div className="football-step">
      <h2>1. Enter the 1X2 odds</h2>
      <div className="calc-chip-row" role="group" aria-label="Odds style">{FORMATS.map(entry => <button key={entry.key} type="button" className={`calc-chip${format === entry.key ? " is-active" : ""}`} aria-pressed={format === entry.key} onClick={() => changeFormat(entry.key)}>{entry.label}</button>)}</div>
    </div>
    <div className="football-inputs">{RESULTS.map((label, i) => <label key={label} className="calc-field"><span className="calc-field-label">{label}</span><input className="calc-text-input" type="text" inputMode={format === "decimal" ? "decimal" : "text"} autoComplete="off" spellCheck={false} aria-invalid={odds[i] === null} aria-describedby="football-inputs-help" value={prices[i]} onChange={event => setPrices(prices.map((price, j) => j === i ? event.target.value : price))} /></label>)}</div>
    <p className={complete ? "calc-note" : "calc-alert"} id="football-inputs-help" aria-live="polite">{complete ? "Use the three odds from one bookmaker, read at the same time." : `Enter all three odds, like ${example}.`}</p>

    <section className="football-price-results" aria-labelledby="football-prices-title">
      <h2 id="football-prices-title">Chances and fair odds</h2>
      {result && complete ? <>
        <div className="football-bar" aria-hidden="true">{result.probabilities.map((chance, i) => <i key={i} style={{ flexGrow: chance }} />)}</div>
        <dl className="football-probabilities">{RESULTS.map((label, i) => <div key={label} data-side={i}><dt>{label}</dt><dd><strong>{(result.probabilities[i] * 100).toFixed(1)}%</strong><span>Fair odds <b>{showOdds(1 / result.probabilities[i], format)}</b></span></dd></div>)}</dl>
        {result.overround < -0.001 ? <p className="calc-alert">These odds add up to less than 100%. That can happen when you mix the best odds of several bookmakers. If they are all from one bookmaker, check them again.</p>
          : <p className="calc-note">Bookmaker margin in these odds: <b>{result.overround.toFixed(2)}%</b>. It is already taken out of the figures here.</p>}
        <p className="football-pick">Tap a bet to check the odds you can get.</p>
        {GROUPS.map(group => <div key={group.title} className="football-group" role="group" aria-label={group.title}>
          <h3>{group.title}<small>{group.note}</small></h3>
          <div>{group.markets.map(market => <button key={market.key} type="button" aria-pressed={selection === market.key} onClick={() => pick(market.key)}><span>{market.label}<small>{market.detail}</small></span><strong>{showOdds(result.markets[market.key].fairOdds, format)}</strong></button>)}</div>
        </div>)}
        <details className="football-methods"><summary>Change how the margin is taken out</summary><div className="calc-chip-row">{METHODS.map(entry => <button key={entry.key} type="button" className={`calc-chip${method === entry.key ? " is-active" : ""}`} aria-pressed={method === entry.key} onClick={() => setMethod(entry.key)}>{entry.label}</button>)}</div><p className="calc-note">Leave it on Proportional if you are not sure. <Link href="/calculator/no-vig" className="calc-link">What the methods do</Link></p></details>
      </> : <p className="calc-alert">Enter all three odds to see the fair odds.</p>}
    </section>

    <section className="football-value" aria-labelledby="football-value-title">
      <h2 id="football-value-title">2. Check the odds you can get</h2>
      <p className="football-chosen">Your bet: <b>{bet.name}</b></p>
      <div className="football-value-inputs">
        <label className="calc-field"><span className="calc-field-label">Odds you can get</span><input className="calc-text-input" type="text" inputMode={format === "decimal" ? "decimal" : "text"} autoComplete="off" spellCheck={false} placeholder={example} value={offered} onChange={event => setOffered(event.target.value)} /></label>
        <label className="calc-field"><span className="calc-field-label">Stake (£)</span><input className="calc-text-input" type="text" inputMode="decimal" autoComplete="off" value={stake} onChange={event => setStake(event.target.value)} /></label>
      </div>
      {chosen && complete && <>
        <div className="football-compare" aria-live="polite">
          <div data-best={verdict !== null && verdict !== "split-better"}><span>The bookmaker’s bet{verdict && verdict !== "split-better" && split ? <em>Pays more</em> : null}</span><strong>{offer ? showOdds(offer, format) : "?"}</strong><small>{offer && stakeOk ? `Returns ${pounds(money * offer)} if it wins` : offer ? "Enter a stake to see the return" : "Enter the odds you can get"}</small></div>
          <div data-best={verdict === "split-better"}><span>Make it yourself{verdict === "split-better" ? <em>Pays more</em> : null}</span><strong>{split ? showOdds(split.odds, format) : "–"}</strong><small>{split ? `${split.parts.map(part => `${pounds(part.stake)} on ${SIDES[part.side]}`).join(", ")}` : stakeOk ? "Not worth it at these odds" : "Enter a stake to see the split"}</small></div>
          <div><span>Fair odds</span><strong>{showOdds(chosen.fairOdds, format)}</strong><small>What it should pay with no margin</small></div>
        </div>
        {verdict && value !== null && best && <p className="football-verdict" data-tone={value > 0.005 ? "up" : "down"}><strong>{verdict === "split-better" ? "Splitting your stake pays more than the bookmaker’s bet." : value > 0.005 ? "The bookmaker’s odds are above the fair odds." : split ? "The bookmaker’s bet pays more than splitting your stake, but less than the fair odds." : "The bookmaker’s odds are below the fair odds."}</strong> {`At ${showOdds(best, format)} you would ${value > 0.005 ? "gain" : "lose"} ${Math.abs(value).toFixed(1)}% on average${stakeOk ? `, about ${pounds(Math.abs(value) / 100 * money)} on a ${pounds(money)} stake` : ""}.`}</p>}
        <p className="calc-note">{chosen.refund ? `The draw (${(chosen.refund * 100).toFixed(1)}% of the time) gives your stake back. ` : ""}The average is over many bets, and it is only as good as the 1X2 odds you entered.</p>
      </>}
    </section>
  </div>;
}
