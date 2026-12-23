// Links from a named player to his returns page. Small generated lists only, never the archive.
import links from '../data/atlas-player-links.json' with { type: 'json' };

/** @returns {{name:string,href:string,roi:number,bets:number}|null} */
export function playerReturns(id) {
  const row = id && Object.hasOwn(links, id) ? links[id] : null;
  return row ? {name:row[3], href:`/return-atlas/players/${row[0]}`, roi:row[1], bets:row[2]} : null;
}

export const signedRoi = roi => `${roi > 0 ? '+' : ''}${roi.toFixed(1)}%`;
