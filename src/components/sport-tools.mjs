// The tool cards under the title of an Atlas page. A page shows its own sport's tools only, with Matchday first.
// Links, pictures and descriptions come from research-tools.ts. Only the short card label is set here.
const ROWS = {
  football: [
    {id:'matchday', label:'Matchday', lead:true},
    {id:'football', label:'Club returns'},
    {id:'managers', label:'Manager returns'},
    {id:'aerial', label:'Air Control'},
  ],
  tennis: [
    {id:'tennis-matchday', label:'Matchday', lead:true},
    {id:'tennis', label:'Player returns'},
    {id:'matchup', label:'Matchup Lab'},
  ],
};
const SPORTS = {football:'football', managers:'football', tennis:'tennis', matchup:'tennis'};

/** @param {string} edition @returns {'football'|'tennis'|null} */
export function sportOf(edition) {
  return SPORTS[edition] ?? null;
}

/** @param {string} edition @returns {{id:string,label:string,lead?:boolean}[]|null} null: this page has no card row. */
export function toolRow(edition) {
  return ROWS[SPORTS[edition]] ?? null;
}
