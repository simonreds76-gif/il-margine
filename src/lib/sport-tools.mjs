// The one list of football and tennis tools. The top menu, the strip under an Atlas title, the tools page and the page
// headers all read their names, links, lines and marks from here. Change a tool once and it changes everywhere.
// title: full name. short: name where the sport is already clear. line: a few words for menus. description: the tools page.

/** @typedef {{id:string, sport:'football'|'tennis', href:string, title:string, short:string, line:string, description:string, mark:string, image?:string}} SportTool */

/** @type {SportTool[]} */
export const SPORT_TOOLS = [
  {id:'matchday', sport:'football', href:'/football-atlas/fixtures', title:'Football Matchday', short:'Matchday', line:'Fixtures and best odds',
    description:'Best UK odds, chances and past meetings for every coming match in the top five leagues.', mark:'matchday', image:'/football-atlas/matchday/mark-v1.svg'},
  {id:'lab', sport:'football', href:'/fair-odds-lab', title:'Fair Odds Lab', short:'Fair Odds Lab', line:'Fair goalscorer odds',
    description:'Our fair goalscorer odds next to bookmaker odds, with expected and confirmed line-ups.', mark:'lab'},
  {id:'aerial', sport:'football', href:'/fair-odds-lab/aerial', title:'Air Control', short:'Air Control', line:'Who heads the shots',
    description:'Who is most likely to head a shot in each match, with heights and header maps.', mark:'aerial', image:'/aerial/mark.webp'},
  {id:'penalties', sport:'football', href:'/penalty-takers', title:'Penalty takers', short:'Penalty takers', line:'Who takes them at each club',
    description:'First, second and third choice at every club, with the evidence and its date.', mark:'penalty'},
  {id:'football', sport:'football', href:'/football-atlas', title:'Club returns', short:'Club returns', line:'What backing a club paid',
    description:'What backing any club has paid since 2012/13, by season, venue and odds.', mark:'football', image:'/images/tools/football-v1.webp'},
  {id:'managers', sport:'football', href:'/manager-atlas', title:'Manager returns', short:'Manager returns', line:'What backing a manager paid',
    description:'The same for managers, at every club they have had, with head to heads.', mark:'managers', image:'/manager-atlas/mark-v2.svg'},
  {id:'tennis-matchday', sport:'tennis', href:'/tennis-matchday', title:'Tennis Matchday', short:'Matchday', line:'Next ATP and Challenger matches',
    description:'The next matches, with past meetings and what backing each player paid.', mark:'tennis-matchday', image:'/tennis-matchday/mark-v2.svg'},
  {id:'matchup', sport:'tennis', href:'/tennis-matchup', title:'Matchup Lab', short:'Matchup Lab', line:'Two players side by side',
    description:'Two players side by side: head to head, serve, return, aces and double faults.', mark:'matchup', image:'/tennis-matchup/court-v1.webp'},
  {id:'tennis', sport:'tennis', href:'/return-atlas', title:'Tennis returns, men', short:'Men’s returns', line:'ATP and Challenger',
    description:'What backing any ATP or Challenger player has paid, by surface, season and odds.', mark:'tennis', image:'/images/tools/tennis-v1.webp'},
  {id:'wta', sport:'tennis', href:'/return-atlas/wta', title:'Tennis returns, women', short:'Women’s returns', line:'WTA Tour and WTA 125',
    description:'The same for players on the WTA Tour and WTA 125.', mark:'tennis', image:'/images/tools/tennis-v1.webp'},
  {id:'players', sport:'tennis', href:'/return-atlas/players', title:'Tennis players A to Z', short:'Players A to Z', line:'A betting record each',
    description:'One page for every active ATP player with 30+ matches, and whether variance explains the return.', mark:'players'},
];

/** @param {string} id @returns {SportTool} */
export function sportTool(id) {
  const found = SPORT_TOOLS.find(tool => tool.id === id);
  if (!found) throw new Error('Unknown tool: ' + id);
  return found;
}

const MATCHDAYS = ['matchday', 'tennis-matchday'];
/** The Matchday menu: what is on, one link per sport. */
export const MATCHDAY_TOOLS = MATCHDAYS.map(sportTool);
/** The Return Atlas menu: past returns only, football then tennis. */
export const ATLAS_TOOLS = ['football', 'managers', 'tennis', 'wta', 'players', 'matchup'].map(sportTool);

/**
 * The strip under an Atlas title: the page's own sport only, Matchday first.
 * Men's and women's returns share one place there, because the ATP / WTA switch sits right under it.
 * @param {string} id the page you are on
 * @returns {{tool:SportTool, label:string, href:string, here:boolean, lead:boolean}[]}
 */
export function toolStrip(id) {
  const page = sportTool(id), returns = page.sport === 'tennis' && (id === 'tennis' || id === 'wta');
  return SPORT_TOOLS.filter(tool => tool.sport === page.sport && tool.id !== 'wta')
    .map(tool => {
      const here = tool.id === id || (returns && tool.id === 'tennis');
      return {tool, label:tool.id === 'tennis' ? 'Player returns' : tool.short, href:here ? page.href : tool.href, here, lead:MATCHDAYS.includes(tool.id)};
    });
}
