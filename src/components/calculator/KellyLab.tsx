"use client";

import { useMemo, useState } from "react";
import {
  FRACTION_COLOURS,
  GrowthCurve,
  MultiLineChart,
  RangeBars,
  formatMoney,
} from "./Charts";
import {
  decimalToImplied,
  expectedValue,
  growthRate,
  kellyFraction,
  parseNumber,
  simulateKelly,
} from "@/lib/calculator/math";

const FRACTIONS = [
  { value: 0.1, label: "Tenth", context: "Our props stakes" },
  { value: 0.25, label: "Quarter", context: "Our tennis stakes" },
  { value: 0.5, label: "Half", context: "Big swings" },
  { value: 1, label: "Full", context: "Biggest swings" },
] as const;

export default function KellyLab() {
  const [bankrollInput, setBankrollInput] = useState("2500");
  const [oddsInput, setOddsInput] = useState("2.10");
  const [probabilityInput, setProbabilityInput] = useState("54");
  const [fraction, setFraction] = useState<number>(0.25);
  const [estimateError, setEstimateError] = useState(0);
  const [bets, setBets] = useState(250);

  const bankroll = Math.max(0, parseNumber(bankrollInput));
  const odds = parseNumber(oddsInput);
  const estimated = Math.min(99, Math.max(1, parseNumber(probabilityInput))) / 100;
  const truth = Math.min(0.99, Math.max(0.01, estimated - estimateError / 100));

  const impliedProbability = decimalToImplied(odds);
  const fullKelly = kellyFraction(odds, estimated);
  const stakeShare = fullKelly * fraction;
  const stake = bankroll * stakeShare;
  const evClaimed = expectedValue(odds, estimated) * 100;
  const evTrue = expectedValue(odds, truth) * 100;
  const hasEdge = fullKelly > 0;

  const runs = useMemo(
    () =>
      FRACTIONS.map((preset) =>
        simulateKelly({
          bankroll: bankroll,
          odds,
          estimatedProbability: estimated,
          trueProbability: truth,
          fraction: preset.value,
          bets,
          paths: 400,
          seed: 8675309,
        })
      ),
    [bankroll, odds, estimated, truth, bets]
  );

  const activeIndex = FRACTIONS.findIndex((preset) => preset.value === fraction);
  const active = runs[activeIndex];

  const growthPoints = useMemo(() => {
    const points: Array<{ f: number; g: number }> = [];
    for (let multiple = 0; multiple <= 2.2; multiple += 0.02) {
      const share = Math.min(fullKelly * multiple, 0.98);
      points.push({ f: multiple, g: share <= 0 ? 0 : growthRate(odds > 1 ? odds : 2.1, truth, share) });
    }
    return points;
  }, [fullKelly, odds, truth]);

  const growthMarkers = FRACTIONS.map((preset) => ({
    f: preset.value,
    g: growthRate(odds > 1 ? odds : 2.1, truth, Math.min(fullKelly * preset.value, 0.98)),
    label: preset.label,
    colour: FRACTION_COLOURS[preset.label],
    active: preset.value === fraction,
  }));

  return (
    <div className="calc-panel">

      <div className="calc-controls calc-controls-three">
        <label className="calc-field">
          <span className="calc-field-label">Your bank (£)</span>
          <input
            type="number"
            inputMode="decimal"
            min={0}
            value={bankrollInput}
            onChange={(event) => setBankrollInput(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
        </label>
        <label className="calc-field">
          <span className="calc-field-label">Decimal odds</span>
          <input
            type="number"
            inputMode="decimal"
            step="0.01"
            min={1.01}
            value={oddsInput}
            onChange={(event) => setOddsInput(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
          <small>These odds need {(impliedProbability * 100).toFixed(1)}% to break even</small>
        </label>
        <label className="calc-field">
          <span className="calc-field-label">Your win chance (%)</span>
          <input
            type="number"
            inputMode="decimal"
            step="0.5"
            min={1}
            max={99}
            value={probabilityInput}
            onChange={(event) => setProbabilityInput(event.target.value)}
            onFocus={(event) => event.target.select()}
            className="calc-text-input"
          />
          <small>
            Value of the bet: {evClaimed >= 0 ? "+" : ""}
            {evClaimed.toFixed(1)}%
          </small>
        </label>
      </div>

      <fieldset className="calc-field calc-field-wide">
        <legend>How much of the full Kelly stake?</legend>
        <div className="calc-fraction-row">
          {FRACTIONS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              className={`calc-fraction${fraction === preset.value ? " is-active" : ""}`}
              onClick={() => setFraction(preset.value)}
              style={{ borderColor: fraction === preset.value ? FRACTION_COLOURS[preset.label] : undefined }}
            >
              <strong style={{ color: FRACTION_COLOURS[preset.label] }}>{preset.label}</strong>
              <span>{preset.context}</span>
            </button>
          ))}
        </div>
      </fieldset>

      <div className="calc-stake-row" aria-live="polite">
        <div className="calc-stake-primary">
          <span>Stake</span>
          <strong className={hasEdge ? "gain" : ""}>{hasEdge ? formatMoney(stake) : "No bet"}</strong>
          <small>
            {hasEdge
              ? `${(stakeShare * 100).toFixed(2)}% of your bank. Full Kelly would be ${(fullKelly * 100).toFixed(1)}%.`
              : "These odds are too low for your win chance, so the stake is zero."}
          </small>
        </div>
        <div className="calc-stake-secondary">
          <div>
            <span>Full Kelly stake</span>
            <strong>{formatMoney(bankroll * fullKelly)}</strong>
            <small>{(fullKelly * 100).toFixed(1)}% of your bank</small>
          </div>
          <div>
            <span>Growth per bet</span>
            <strong>{(active ? active.growthPerBet * 100 : 0).toFixed(3)}%</strong>
            <small>long-run average at this stake</small>
          </div>
        </div>
      </div>

      <div className="calc-error-dial">
        <label className="calc-field">
          <span className="calc-field-label">
            If your win chance is too high by{" "}
            <strong>
              {estimateError.toFixed(1)} point{estimateError === 1 ? "" : "s"}
            </strong>
          </span>
          <input
            type="range"
            min={0}
            max={8}
            step={0.5}
            value={estimateError}
            onChange={(event) => setEstimateError(Number(event.target.value))}
          />
        </label>
        <p>
          You stake for {(estimated * 100).toFixed(1)}%, but the bets win {(truth * 100).toFixed(1)}% of the time. The real value is{" "}
          <strong className={evTrue >= 0 ? "gain" : "loss"}>
            {evTrue >= 0 ? "+" : ""}
            {evTrue.toFixed(1)}%
          </strong>
          {" "}per bet.
        </p>
      </div>

      <div className="calc-chart-frame">
        <div className="calc-chart-head">
          <div>
            <h3>Your bank over 400 test runs</h3>
          </div>
          <ul className="calc-legend">
            {FRACTIONS.map((preset) => (
              <li key={preset.label}>
                <i style={{ background: FRACTION_COLOURS[preset.label] }} className="key-line" />
                {preset.label}
              </li>
            ))}
          </ul>
        </div>
        <MultiLineChart
          x={runs[0].x}
          baseline={bankroll}
          logScale
          xLabel="bets placed"
          series={runs.map((run, index) => ({
            label: FRACTIONS[index].label,
            colour: FRACTION_COLOURS[FRACTIONS[index].label],
            values: run.median,
            active: FRACTIONS[index].value === fraction,
            band: { lo: run.lo, hi: run.hi },
          }))}
          ariaLabel={`Typical simulated bankroll over ${bets} bets at each Kelly fraction, on a logarithmic scale.`}
        />
        <p className="calc-note">
          The shaded band holds 9 in 10 runs for the stake you picked. The scale is stretched so that steady growth looks like a straight line.
        </p>
      </div>

      <div className="calc-split">
        <div className="calc-subcard">
          <h3>Where each stake finishes</h3>
          <RangeBars
            baseline={bankroll}
            rows={runs.map((run, index) => ({
              label: FRACTIONS[index].label,
              colour: FRACTION_COLOURS[FRACTIONS[index].label],
              lo: run.terminal.p05,
              mid: run.terminal.p50,
              hi: run.terminal.p95,
              active: FRACTIONS[index].value === fraction,
            }))}
          />
        </div>

        <div className="calc-subcard">
          <h3>How far the bank falls on the way</h3>
          <div className="calc-table-scroll" role="region" aria-label="Kelly fraction drawdown comparison" tabIndex={0}><table className="calc-table">
            <thead>
              <tr>
                <th scope="col">Stake</th>
                <th scope="col">Usual fall</th>
                <th scope="col">Worst 1 in 20</th>
                <th scope="col">Ends below half</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run, index) => (
                <tr key={FRACTIONS[index].label} className={FRACTIONS[index].value === fraction ? "is-active" : ""}>
                  <th scope="row" style={{ color: FRACTION_COLOURS[FRACTIONS[index].label] }}>
                    {FRACTIONS[index].label}
                  </th>
                  <td>{(run.medianDrawdownPct * 100).toFixed(0)}%</td>
                  <td>{(run.severeDrawdownPct * 100).toFixed(0)}%</td>
                  <td>{(run.halvedProbability * 100).toFixed(0)}%</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <p className="calc-note">
            A fall is measured from the highest point your bank had reached.
          </p>
        </div>
      </div>

      <div className="calc-chart-frame">
        <div className="calc-chart-head">
          <div>
            <h3>Growth against stake size</h3>
          </div>
        </div>
        <GrowthCurve
          points={growthPoints}
          markers={growthMarkers}
          ariaLabel="Expected log growth per bet plotted against stake as a multiple of full Kelly. The optimum moves when the assumed true probability changes."
        />
        <p className="calc-note">
          Growth is highest at full Kelly, if your win chance is right. Move the slider above and the peak moves left: the same stake becomes too big.
        </p>
      </div>

      <div className="calc-bet-slider">
        <label className="calc-field">
          <span className="calc-field-label">
            Bets in each run <strong>{bets}</strong>
          </span>
          <input
            type="range"
            min={50}
            max={1000}
            step={25}
            value={bets}
            onChange={(event) => setBets(Number(event.target.value))}
          />
        </label>
      </div>
    </div>
  );
}
