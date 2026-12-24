// The site menu's Matchday and Return Atlas links. One list, read by GlobalNav and by its test.
// Matchday is its own menu: what is on, in each sport. It is not a returns archive, so it is not in the Atlas menu.
export const MATCHDAY_LINKS = [
  {href:'/football-atlas/fixtures', label:'Football Matchday', description:'Upcoming fixtures, best odds & H2H', image:'/football-atlas/matchday/mark-v1.svg'},
  {href:'/tennis-matchday', label:'Tennis Matchday', description:'Upcoming ATP & Challenger matches', image:'/tennis-matchday/mark-v2.svg'},
];
export const ATLAS_LINKS = [
  {href:'/football-atlas', label:'Club returns', description:'Club ROI & results', sport:'football', heading:'Football'},
  {href:'/manager-atlas', label:'Manager returns', description:'Manager ROI & H2H', sport:'football', heading:''},
  {href:'/return-atlas', label:'Men’s player returns', description:'ATP & Challenger', sport:'tennis', heading:'Tennis'},
  {href:'/return-atlas/wta', label:'Women’s player returns', description:'WTA Tour & WTA 125', sport:'tennis', heading:''},
  {href:'/return-atlas/players', label:'Players A to Z', description:'A betting record each', sport:'tennis', heading:''},
  {href:'/tennis-matchup', label:'Matchup Lab', description:'Head-to-head & player stats', sport:'tennis', heading:''},
];
