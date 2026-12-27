import { settleHandicap, showLine, splitLine, type HandicapOutcome } from "@/lib/calculator/handicap";

const LINES = [0, -0.25, -0.5, -0.75, -1, -1.25, -1.5, -1.75, -2];
const MARGINS: [number, string][] = [[3, "Win by 3+"], [2, "Win by 2"], [1, "Win by 1"], [0, "Draw"], [-1, "Lose by 1"], [-2, "Lose by 2"], [-3, "Lose by 3+"]];
const WORDS: Record<HandicapOutcome, string> = { win: "Win", halfWin: "Half win", refund: "Stake back", halfLose: "Half loss", lose: "Loss" };

function Chart({ caption, lines, margins }: { caption: string; lines: number[]; margins: [number, string][] }) {
  return <div className="handicap-chart"><table><caption>{caption}</caption>
    <thead><tr><th scope="col">Line</th>{margins.map(([, label]) => <th key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{lines.map(line => <tr key={line}><th scope="row">{showLine(line)}{splitLine(line) ? <small>{splitLine(line)}</small> : null}</th>
      {margins.map(([margin, label]) => { const outcome = settleHandicap(line, margin); return <td key={label} data-outcome={outcome}>{WORDS[outcome]}</td>; })}</tr>)}</tbody></table></div>;
}

/** Every common line and what each result does to the bet, worked out by the same rule as the calculator. */
export default function HandicapChart() {
  return <section className="handicap-charts" aria-labelledby="handicap-chart-title">
    <h2 id="handicap-chart-title">Asian handicap chart</h2>
    <p>Find your line on the left, then read across to the result of the team you backed.</p>
    <Chart caption="Minus lines: your team starts behind" lines={LINES} margins={MARGINS.slice(0, 5)} />
    <Chart caption="Plus lines: your team starts ahead" lines={LINES.slice(1).map(line => -line)} margins={MARGINS.slice(2)} />
  </section>;
}
