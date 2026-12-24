/** The colour each bookmaker is known by. Their marks are see-through, so it goes behind them. */
export const brandTiles: Record<string, string> = {
  bet365: '#007b5b', paddypower: '#004833', ladbrokes: '#ed1c24',
  coral: '#0054a6', williamhill: '#00143c', skybet: '#003b7a',
  betmgm: '#111111', betmgmuk: '#111111', betfred: '#003b7a',
  unibet: '#147b45', betway: '#111111', boylesports: '#003b7a',
  betvictor: '#ffffff', '10bet': '#ffffff', pricedup: '#ffffff',
  bwin: '#ffffff', akbets: '#101010', betahoy: '#004c84',
  betgoodwin: '#102444', quinnbet: '#006c43', starsports: '#123e6d', betfairsportsbook: '#ffb80c', betfairexchange: '#ffb80c',
  grosvenor: '#000000',
};
/** Marks beside odds. No tile: the file already is a full coloured icon. `scale` fills the square. */
export const oddsMarks: Record<string, { file: string; tile?: string; scale?: number; wide?: true }> = {
  Bet365: { file: 'comparison/b3.svg', tile: brandTiles.bet365, scale: 1.25 },
  'William Hill': { file: 'comparison/wh.svg', tile: brandTiles.williamhill },
  Unibet: { file: 'comparison/un.svg', tile: brandTiles.unibet, scale: 1.45 },
  Betfred: { file: 'comparison/fr.svg', tile: brandTiles.betfred },
  Ladbrokes: { file: 'comparison/ld.svg', tile: brandTiles.ladbrokes, scale: 1.2 },
  BetVictor: { file: 'betvictor.png' },
  'Sky Bet': { file: 'skybet.png' },
  'Paddy Power': { file: 'comparison/pp.svg', tile: brandTiles.paddypower, scale: 1.15 },
  Grosvenor: { file: 'grosvenor.svg', tile: brandTiles.grosvenor, scale: .84 },
  '888sport': { file: '888sport.svg', scale: 1.6 },
  Betfair: { file: 'betfair-icon.png' },
  Pinnacle: { file: 'pinnacle.png', wide: true },
};
