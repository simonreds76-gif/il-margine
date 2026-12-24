/* Three things to know, each shown with the piece of the board it explains. The figures are examples. */
export default function AirGuide() {
  return <section className="fm-guide" aria-labelledby="air-guide-title">
    <h2 id="air-guide-title">How to read a match</h2>
    <ol>
      <li><div className="fm-example" aria-hidden="true"><span className="ac-ex-chance"><b>46%</b><i><i style={{ width: '46%' }} /></i></span></div>
        <h3>The chance of a headed shot</h3><p>At least one headed attempt in the match, if he starts. Open a player for the fair odds and his last six matches.</p></li>
      <li><div className="fm-example" aria-hidden="true"><svg className="ac-pitch" viewBox="-12 -2.6 24 10"><g className="ac-lines"><path d="M-12 0H12M-9.16 0V5.5H9.16V0" /></g><path className="ac-goal" d="M-3.66 0V-2H3.66V0" /><g className="ac-dot" data-own="true"><circle cx="-2" cy="4" r="1.1" /><circle cx="3" cy="6" r=".7" /></g><g className="ac-dot" data-own="false"><circle cx="1" cy="3" r=".9" /></g></svg></div>
        <h3>Where the headers come from</h3><p>Full dots are the club&rsquo;s own headed shots. Rings are the ones the opponent allowed. Where both cluster, look closer.</p></li>
      <li><div className="fm-example" aria-hidden="true"><span className="ac-ex-height"><i style={{ height: 34 }} /><i style={{ height: 46 }} /><i style={{ height: 64 }} /><i style={{ height: 54 }} /></span></div>
        <h3>Size is only part of it</h3><p>Height helps a little. How often a player heads at goal, and how much the opponent allows, matter far more.</p></li>
    </ol>
  </section>;
}
