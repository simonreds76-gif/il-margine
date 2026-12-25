// The questions on /track-record. One list feeds the page and the FAQ data for search engines.
export const RECORD_QUESTIONS = [
  {title: 'Reading the numbers', items: [
    {q: 'What is ROI, and is it the same as yield?', a: 'ROI is profit divided by everything staked. Bettors usually call it yield, and here the two mean the same thing. A yield of +10% means 10 units of profit for every 100 units staked. It is not how much a bank has grown.'},
    {q: 'What is a unit?', a: 'A unit is your normal stake, whatever you choose it to be. Many bettors use 1% of their bank. Our stakes run from 0.25u to 1.5u. If your unit is £10, a 0.75u bet is £7.50.'},
    {q: 'What strike rate do you need to make a profit?', a: 'It depends on the odds. The break-even strike rate is 1 ÷ the odds: 50% at 2.00, 40% at 2.50, 33.3% at 3.00. So a strike rate says little without the odds beside it. A bettor who wins 40% at 3.00 is well ahead, and one who wins 60% at 1.50 is losing.'},
    {q: 'What is a drawdown?', a: 'The biggest fall from a high point in the profit line to the low that came after it. Every bettor has them, winners too. It tells you how much bank you need: if 1 unit is 5% of your bank, a 15 unit drawdown costs you 75% of it.'},
    {q: 'Is the profit an edge, or just variance?', a: 'Variance is the normal swing of results, good and bad. The variance range is where 95 in 100 records like this would finish with no edge at all. A yield above it is hard to explain by luck alone, but it is not proof, and the next season can still lose. Bets on the same match tend to win and lose together, so we count each match once when we work out the range.'},
    {q: 'How many bets before a yield means anything?', a: 'Hundreds, and more at bigger odds. After 50 level stakes bets at 2.50, a bettor with no edge can easily be anywhere from -34% to +34%. After 1,000 bets that shrinks to about -8% to +8%. Be careful with any short record, ours included.'},
    {q: 'Do you show closing line value (CLV)?', a: 'Not yet. CLV compares the odds you took with the closing line, the last odds before the start. Beating it again and again is one of the best signs of an edge, and it shows sooner than profit does. We do not have a closing price for every bet here, so we do not quote a figure. You can work out your own with the [closing line calculator](/calculator/closing-line).'},
  ]},
  {title: 'How a bet gets on the record', items: [
    {q: 'Which odds go on the record?', a: 'The odds at the bookmaker we name when we post the tip. They stay the same if the price shortens or drifts later. We do not go back and use a better price from somewhere else.'},
    {q: 'Do losing bets stay on the record?', a: 'Yes. Losers sit next to winners, with the same details. If a bet was settled wrongly we correct it. If you spot a mistake, [tell us](/contact).'},
    {q: 'How do you count void bets?', a: 'A void bet returns the stake, so it adds nothing: no win, no loss, no stake. A player bet is often void when the player does not take part, but the rules differ between bookmakers.'},
    {q: 'Why are the first bets shown as one total?', a: 'From October 2024 to January 2026 the bets went out on our old Telegram channel. That channel was deleted, so we cannot list those bets one by one. We carry them forward as totals, with every stake counted as 1 unit. Some of the detail for that period, such as win counts and the split by competition, is an estimate. Every bet since 4 February 2026 is listed.'},
    {q: 'Where can I see each bet?', a: 'The [football tips](/player-props#picks) page lists the latest 500 settled bets, and every older one is a point on its profit chart. The [tennis tips](/tennis-tips#picks) page works the same way.'},
  ]},
  {title: 'If you follow the tips', items: [
    {q: 'Will I get the same yield?', a: 'Probably not. Odds often shorten once a tip is out, and that takes the value away. If the true chance is 44%, odds of 2.50 are worth +10% and odds of 2.30 only +1.2%. Bookmakers can also limit your stakes. Our record shows our price, not yours.'},
    {q: 'How much should I stake?', a: 'Only what you can afford to lose. With level stakes you put the same amount on every bet, which is simple and easy to check. The Kelly method stakes more when the edge is bigger, but it is only as good as your estimate, so many bettors use a quarter of it. Try both with the [returns calculator](/calculator/returns) and the [Kelly calculator](/calculator/kelly).'},
    {q: 'Does a good record mean the next bets will win?', a: 'No. It shows what happened. Even with a real edge, losing weeks and months are normal.'},
  ]},
];
