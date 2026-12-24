import { BookMark, ChanceBar, Move } from '@/components/match-odds/MatchOdds';

/* Three things to know, each shown with the piece of the board it explains. The figures are examples. */
const sample = { league: '', home: '', away: '', kickoff: '', readAt: '', books: 11, top: [], chance: [.52, .26, .22], move: null };
export default function MatchdayGuide() {
  return <section className="fm-guide" id="fixture-guide" aria-labelledby="fixture-guide-title">
    <h2 id="fixture-guide-title">How to read a match</h2>
    <ol>
      <li><div className="fm-example" aria-hidden="true"><span className="fm-ex-odds"><b>1.95</b><BookMark book="Ladbrokes" /><Move value={-6} /></span></div>
        <h3>The best odds, and who has them</h3><p>We compare 11 UK bookmakers. Green means the odds have shortened since opening, amber means they have drifted.</p></li>
      <li><div className="fm-example" aria-hidden="true"><ChanceBar odds={sample} names={['Home', 'Away']} /></div>
        <h3>The real chance behind them</h3><p>Home, draw and away with the bookmaker margin taken out. It is the market&rsquo;s view, not our prediction.</p></li>
      <li><div className="fm-example" aria-hidden="true"><span className="fm-ex-roi"><b>5</b> away wins <span className="fm-roi" data-tone="up">+16.7%</span></span></div>
        <h3>What backing it paid before</h3><p>Open a match to see 1u on each result in every past meeting. Under three meetings the figure stays grey.</p></li>
    </ol>
  </section>;
}
