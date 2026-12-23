const {test}=require('node:test');
const assert=require('node:assert/strict');
const teams=require('../../data/goalscorer/world-cup-2026-penalty-takers.json');
const notes=[];
(function walk(node,name){if(!node||typeof node!=='object')return;for(const [key,value] of Object.entries(node)){if(key==='squad_note')notes.push([name,value]);else walk(value,Array.isArray(node)?name:key);}})(teams,'');
test('World Cup squad notes hold no leftover code or links',()=>{
  assert.equal(notes.length,48);
  for(const [team,note] of notes) assert.doesNotMatch(note,/ The\. |<!--|-->|https?:|\[\[|\{\{|&\w+;/,team);
});
test('the coach name ends with a full stop before the squad news starts',()=>{
  for(const [team,note] of notes) if(note.startsWith('Coach:')) assert.match(note,/^Coach: (?:(?!announce)[^.])+\. \S/,note);
});
