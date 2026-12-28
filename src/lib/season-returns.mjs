// This season's club returns, most profitable first. Works on the saved club records.
/** @typedef {{label:string,bets:number,wins:number,profit:number,roi:number,expected:number,wonAbove:number}} Line */

/**
 * @template {{name:string,seasons:Line[],home:Line,away:Line}} T
 * @param {T[]} records
 * @returns {{season:string,clubs:(T & {now:Line})[]}}
 */
export function seasonReturns(records) {
  const season = records.reduce((latest, record) => (record.seasons[0]?.label ?? '') > latest ? record.seasons[0].label : latest, '');
  const clubs = records.flatMap(record => record.seasons[0]?.label === season ? [{ ...record, now: record.seasons[0] }] : [])
    .sort((a, b) => b.now.profit - a.now.profit || a.name.localeCompare(b.name, 'en-GB'));
  return { season, clubs };
}
