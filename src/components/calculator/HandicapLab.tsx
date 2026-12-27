"use client";

import { useMemo, useState } from "react";
import type { OddsFormat } from "@/lib/calculator/math";
import { readOdds, showOdds } from "@/lib/calculator/football";
import { fairChances, handicapGroups, handicapPrice, handicapReturn, handicapValue, mainLine, scoreGrid, showLine, splitLine, type HandicapOutcome, type HandicapResult } from "@/lib/calculator/handicap";

const FORMATS: { key: OddsFormat; label: string; example: string; match: string }[] = [
  { key: "decimal", label: "Decimal", example: "1.95", match: "2.50" }, { key: "fractional", label: "Fractional", example: "10/11", match: "6/4" }, { key: "american", label: "American", example: "-110", match: "+150" },
];
const LINES = Array.from({ length: 25 }, (_, i) => i / 4 - 3);
const OUTCOMES: Record<HandicapOutcome, string> = { win: "Win", halfWin: "Half win", refund: "Stake back", halfLose: "Half loss", lose: "Loss" };
const RESULTS = ["Home win", "Draw", "Away win"];
const pounds = (value: number) => `£${value.toFixed(2)}`;
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;

export default function HandicapLab() {
  const [format, setFormat] = useState<OddsFormat>("decimal");
  const [side, setSide] = useState<"home" | "away">("home");
  const [line, setLine] = useState(-0.75);
  const [offered, setOffered] = useState("1.95");
  const [stake, setStake] = useState("10");
  const [prices, setPrices] = useState(["1.70", "3.80", "5.00"]);

  const offer = readOdds(offered, format), money = Number(stake.replace(",", ".")), stakeOk = Number.isFinite(money) && money > 0 && money <= 100000;
  const odds = prices.map(price => readOdds(price, format)), key = odds.every(price => price !== null) ? odds.join() : "";
  const cells = useMemo(() => { const chances = key ? fairChances(key.split(",").map(Number)) : null; return chances && scoreGrid(chances[0], chances[2]); }, [key]);
  const price = cells && handicapPrice(cells, side, line), value = price && offer ? handicapValue(price, offer) * 100 : null;
  const groups = handicapGroups(line), team = side === "home" ? "Home" : "Away", halves = splitLine(line);
  const { example, match } = FORMATS.find(entry => entry.key === format)!;
  const middle = cells ? mainLine(cells) : 0, shown = Array.from({ length: 9 }, (_, i) => middle + 1 - i / 4).filter(entry => Math.abs(entry) <= 3);

  function changeFormat(next: OddsFormat) {
    const convert = (text: string) => { const read = readOdds(text, format); return read ? showOdds(read, next).replace("−", "-") : text; };
    setPrices(prices.map(convert)); setOffered(convert(offered)); setFormat(next);
  }
  // A new bet needs its own odds, so the old ones never judge it.
  function pick(nextSide: "home" | "away", nextLine: number) { if (nextSide !== side || nextLine !== line) { setSide(nextSide); setLine(nextLine); setOffered(""); } }

  return <div className="calc-panel football-price-tool handicap-tool">
    <div className="football-step">
      <h2>1. Your bet</h2>
      <div className="calc-chip-row" role="group" aria-label="Odds style">{FORMATS.map(entry => <button key={entry.key} type="button" className={`calc-chip${format === entry.key ? " is-active" : ""}`} aria-pressed={format === entry.key} onClick={() => changeFormat(entry.key)}>{entry.label}</button>)}</div>
    </div>
    <div className="handicap-inputs">
      <label className="calc-field"><span className="calc-field-label">Team</span><select className="calc-text-input" value={side} onChange={event => setSide(event.target.value as "home" | "away")}><option value="home">Home</option><option value="away">Away</option></select></label>
      <label className="calc-field"><span className="calc-field-label">Handicap</span><select className="calc-text-input" value={line} onChange={event => setLine(Number(event.target.value))}>{LINES.map(entry => <option key={entry} value={entry}>{showLine(entry)}{splitLine(entry) ? ` (${splitLine(entry)})` : ""}</option>)}</select></label>
      <label className="calc-field"><span className="calc-field-label">Odds you can get</span><input className="calc-text-input" type="text" inputMode={format === "decimal" ? "decimal" : "text"} autoComplete="off" spellCheck={false} placeholder={example} value={offered} onChange={event => setOffered(event.target.value)} /></label>
      <label className="calc-field"><span className="calc-field-label">Stake (£)</span><input className="calc-text-input" type="text" inputMode="decimal" autoComplete="off" value={stake} onChange={event => setStake(event.target.value)} /></label>
    </div>
    {halves && <p className="calc-note">{showLine(line)} is two bets in one: half your stake on {halves.split(", ")[0]} and half on {halves.split(", ")[1]}.</p>}

    <section className="handicap-results" aria-labelledby="handicap-results-title">
      <h2 id="handicap-results-title">What {team} {showLine(line)} pays</h2>
      <ul aria-live="polite">{groups.map(group => { const back = offer && stakeOk ? handicapReturn(group.outcome, offer, money) : null; return <li key={group.label} data-outcome={group.outcome}>
        <span><b>{group.label}</b>{price ? <small>{percent(priceShare(price, group.outcome))} of the time</small> : null}</span>
        <em>{OUTCOMES[group.outcome]}</em>
        <strong>{back === null ? "?" : pounds(back)}<small>{back === null ? "" : back === money ? "no gain, no loss" : `${back > money ? "+" : "−"}${pounds(Math.abs(back - money))}`}</small></strong>
      </li>; })}</ul>
      {!(offer && stakeOk) && <p className="calc-alert">{offer ? "Enter a stake to see the money." : `Enter the odds you can get, like ${example}.`}</p>}
      <p className="calc-note">The money is what comes back to you, with your stake in it. The score that counts is after 90 minutes plus stoppage time.</p>
    </section>

    <section className="football-value" aria-labelledby="handicap-value-title">
      <h2 id="handicap-value-title">2. Is it a good price?</h2>
      <p className="football-chosen">Enter the normal match odds. They give the fair odds for every handicap.</p>
      <div className="football-inputs">{RESULTS.map((label, i) => <label key={label} className="calc-field"><span className="calc-field-label">{label}</span><input className="calc-text-input" type="text" inputMode={format === "decimal" ? "decimal" : "text"} autoComplete="off" spellCheck={false} aria-invalid={odds[i] === null} value={prices[i]} onChange={event => setPrices(prices.map((entry, j) => j === i ? event.target.value : entry))} /></label>)}</div>
      {price && cells ? <>
        <div className="football-compare handicap-compare" aria-live="polite">
          <div data-best={value !== null && value > 0.005}><span>Odds you can get</span><strong>{offer ? showOdds(offer, format) : "?"}</strong><small>{team} {showLine(line)}</small></div>
          <div><span>Fair odds</span><strong>{showOdds(price.fairOdds, format)}</strong><small>What it should pay with no margin</small></div>
        </div>
        {offer && value !== null ? <p className="football-verdict" data-tone={value > 0.005 ? "up" : "down"}><strong>{value > 0.005 ? "Your odds are above the fair odds." : "Your odds are below the fair odds."}</strong> {`At ${showOdds(offer, format)} you would ${value > 0.005 ? "gain" : "lose"} ${Math.abs(value).toFixed(1)}% on average${stakeOk ? `, about ${pounds(Math.abs(value) / 100 * money)} on a ${pounds(money)} stake` : ""}.`}</p> : <p className="calc-note">Enter the odds you can get for {team} {showLine(line)} to check them.</p>}

        <h3 className="handicap-lines-title">Fair odds for the other lines<small>Tap one to use it</small></h3>
        <table className="handicap-lines"><thead><tr><th scope="col">Home</th><th scope="col">Away</th></tr></thead>
          <tbody>{shown.map(entry => <tr key={entry}>{(["home", "away"] as const).map(who => { const own = who === "home" ? entry : -entry || 0; return <td key={who}><button type="button" aria-pressed={side === who && line === own} onClick={() => pick(who, own)}><span>{showLine(own)}</span><strong>{showOdds(handicapPrice(cells, who, own).fairOdds, format)}</strong></button></td>; })}</tr>)}</tbody></table>
        <p className="calc-note">The bookmaker’s margin is taken out of the match odds first. The fair odds are an estimate, and only as good as the odds you entered.</p>
      </> : <p className="calc-alert">{key ? "These odds don’t look right. Check them again." : `Enter all three match odds, like ${match}.`}</p>}
    </section>
  </div>;
}

function priceShare(price: HandicapResult, outcome: HandicapOutcome) { return price[outcome]; }
