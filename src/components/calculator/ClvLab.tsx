"use client";

import { useMemo, useState } from "react";
import { formatMoney } from "./Charts";
import {
  DevigMethod,
  closingLineValue,
  decimalToImplied,
  parseNumber,
} from "@/lib/calculator/math";

const METHOD_LABEL: Record<DevigMethod, string> = {
  proportional: "Proportional",
  shin: "Shin",
  oddsRatio: "Odds ratio",
};

export default function ClvLab() {
  const [taken, setTaken] = useState("2.10");
  const [closing, setClosing] = useState("1.95");
  const [closingOpposite, setClosingOpposite] = useState("1.95");
  const [method, setMethod] = useState<DevigMethod>("shin");
  const [stake, setStake] = useState("50");
  const [bets, setBets] = useState(200);

  const takenOdds = parseNumber(taken);
  const closingOdds = parseNumber(closing);
  const oppositeOdds = parseNumber(closingOpposite);
  const stakeValue = Math.max(0, parseNumber(stake));

  const result = useMemo(
    () => closingLineValue(takenOdds, closingOdds, oppositeOdds, method),
    [takenOdds, closingOdds, oppositeOdds, method]
  );

  const usable = takenOdds > 1 && closingOdds > 1 && oppositeOdds > 1;
  const projectedProfit = stakeValue * bets * (result.expectedValuePct / 100);
  const takenImplied = decimalToImplied(takenOdds) * 100;
  const closingImplied = decimalToImplied(closingOdds) * 100;
  const fairImplied = result.fairClosingProbability * 100;

  const scale = Math.max(takenImplied, closingImplied, fairImplied, 1) * 1.15;

  return (
    <div className="calc-panel">

      <div className="calc-controls calc-controls-three">
        <label className="calc-field">
          <span className="calc-field-label">Odds you took</span>
          <input
            type="number"
            inputMode="decimal"
            step="0.01"
            min={1.01}
            value={taken}
            onChange={(event) => setTaken(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
          <small>{takenImplied.toFixed(2)}% implied</small>
        </label>
        <label className="calc-field">
          <span className="calc-field-label">Closing odds, same bet</span>
          <input
            type="number"
            inputMode="decimal"
            step="0.01"
            min={1.01}
            value={closing}
            onChange={(event) => setClosing(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
          <small>{closingImplied.toFixed(2)}% implied</small>
        </label>
        <label className="calc-field">
          <span className="calc-field-label">Closing odds, other side</span>
          <input
            type="number"
            inputMode="decimal"
            step="0.01"
            min={1.01}
            value={closingOpposite}
            onChange={(event) => setClosingOpposite(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
          <small>so the margin can be taken out</small>
        </label>
      </div>

      {!usable && <p role="alert" className="calc-alert">Enter all three odds, each above 1.00, to see the result.</p>}
      <div hidden={!usable}>
      <div className="calc-chip-row">
        {(Object.keys(METHOD_LABEL) as DevigMethod[]).map((key) => (
          <button
            key={key}
            type="button"
            className={`calc-chip${method === key ? " is-active" : ""}`}
            onClick={() => setMethod(key)}
          >
            {METHOD_LABEL[key]}
          </button>
        ))}
      </div>

      <div className="calc-clv-visual">
        <div className="calc-clv-row">
          <span>Your odds</span>
          <div className="calc-clv-track">
            <i style={{ width: `${(takenImplied / scale) * 100}%`, background: "linear-gradient(90deg,#2e947e,#7df4c9)" }} />
          </div>
          <strong>{takenImplied.toFixed(2)}%</strong>
        </div>
        <div className="calc-clv-row">
          <span>Fair close</span>
          <div className="calc-clv-track">
            <i style={{ width: `${(fairImplied / scale) * 100}%`, background: "linear-gradient(90deg,#33566b,#6fb6d8)" }} />
          </div>
          <strong>{fairImplied.toFixed(2)}%</strong>
        </div>
        <div className="calc-clv-row">
          <span>Closing odds</span>
          <div className="calc-clv-track">
            <i style={{ width: `${(closingImplied / scale) * 100}%`, background: "linear-gradient(90deg,#4a4030,#eac77b)" }} />
          </div>
          <strong>{closingImplied.toFixed(2)}%</strong>
        </div>
        <p className="calc-note">
          Each bar is the win chance the odds need. Shorter is better: if yours is shorter than the fair close, you beat the closing line.
        </p>
      </div>

      <div className="calc-metrics" aria-live="polite">
        <div className="calc-metric is-accent">
          <span>Closing line value</span>
          <strong className={result.probabilityClvPct >= 0 ? "gain" : "loss"}>
            {result.probabilityClvPct >= 0 ? "+" : ""}
            {result.probabilityClvPct.toFixed(2)}%
          </strong>
          <small>against the fair closing odds</small>
        </div>
        <div className="calc-metric">
          <span>Change in the odds</span>
          <strong className={result.priceClvPct >= 0 ? "gain" : "loss"}>
            {result.priceClvPct >= 0 ? "+" : ""}
            {result.priceClvPct.toFixed(2)}%
          </strong>
          <small>{result.beatTheClose ? "you beat the close" : "the close beat you"}</small>
        </div>
        <div className="calc-metric">
          <span>Expected value</span>
          <strong className={result.expectedValuePct >= 0 ? "gain" : "loss"}>
            {result.expectedValuePct >= 0 ? "+" : ""}
            {result.expectedValuePct.toFixed(2)}%
          </strong>
          <small>if the fair closing chance is right</small>
        </div>
        <div className="calc-metric">
          <span>Over {bets} bets at {formatMoney(stakeValue)}</span>
          <strong className={projectedProfit >= 0 ? "gain" : "loss"}>
            {projectedProfit >= 0 ? "+" : ""}
            {formatMoney(projectedProfit)}
          </strong>
          <small>on average</small>
        </div>
      </div>

      <div className="calc-controls">
        <label className="calc-field">
          <span className="calc-field-label">Stake per bet</span>
          <input
            type="number"
            inputMode="decimal"
            min={0}
            value={stake}
            onChange={(event) => setStake(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
        </label>
        <label className="calc-field">
          <span className="calc-field-label">
            Bets like this one <strong>{bets}</strong>
          </span>
          <input
            type="range"
            min={20}
            max={1000}
            step={20}
            value={bets}
            onChange={(event) => setBets(Number(event.target.value))}
          />
        </label>
      </div>

      </div>
    </div>
  );
}
