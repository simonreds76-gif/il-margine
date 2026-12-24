// The tools shown under the title of a tennis page. Tennis pages show tennis tools only:
// football tools stay in the site menu and on the Research tools page.
// Links, pictures and descriptions come from research-tools.ts. Only the short card label is set here,
// and Matchday's own picture: a fixture list, so the card reads as "today's matches" at a glance.
const TENNIS = [
  {id:'tennis-matchday', label:'Matchday', lead:true, image:'/tennis-matchday/fixtures-v1.svg'},
  {id:'tennis', label:'Player returns'},
  {id:'matchup', label:'Matchup Lab'},
];

/** @param {string} edition @returns {{id:string,label:string,lead?:boolean,image?:string}[]|null} null: the page keeps the older edition tabs. */
export function toolRow(edition) {
  return edition === 'tennis' || edition === 'matchup' ? TENNIS : null;
}
