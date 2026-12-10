const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
require.extensions[".ts"] = (mod,filename) => {
  const source=fs.readFileSync(filename,"utf8");
  mod._compile(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,filename);
};
const {IdentityMap} = require("../../src/lib/identity-map.ts");

test("same decisions and evidence mode as Python", () => {
  const data = JSON.parse(fs.readFileSync(path.join(__dirname,"identity-map-cases.json"),"utf8"));
  const lookup = new IdentityMap(data.pack);
  assert.equal(lookup.lookupPublic(data.cases[0][0]),null);
  for (const [query, id, status] of data.cases) {
    assert.deepEqual(lookup.lookup(query), id ? {id,status,mode:query.mode ?? "confirmed-only"} : null,JSON.stringify(query));
  }
});
