const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');
const ts = require('typescript');
const root = path.resolve(__dirname, '../..');
const source = path.join(root, 'src/lib/team-logos.ts');
const names = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(root, 'src/lib/football-club-names.ts'), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: names, exports: names.exports });
const folding = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(root, 'src/lib/player-name-matching.ts'), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: folding, exports: folding.exports });
const moduleResult = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(source, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
}).outputText, { module: moduleResult, exports: moduleResult.exports, require: (name) => name === './football-club-names' ? names.exports : name === './player-name-matching' ? folding.exports : createRequire(source)(name) });
const { resolveTeamLogoPath } = moduleResult.exports;
const europe = require('../../data/team-logos/europe.json');

function checkFile(team, category) {
  const logo = resolveTeamLogoPath(team, category);
  assert.ok(logo, `No crest for ${team}`);
  const bytes = fs.readFileSync(path.join(root, 'public', logo));
  assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', `${team}: not PNG`);
  assert.ok(bytes.readUInt32BE(16) >= 32 && bytes.readUInt32BE(20) >= 32, `${team}: too small`);
  return logo;
}

test('Villarreal spelling aliases resolve to the same real crest', () => {
  for (const category of ['laliga', 'all', 'props', 'ucl']) {
    assert.equal(checkFile('Villareal', category), checkFile('Villarreal', category));
  }
});

test('every 2026/27 Champions League club resolves to a real local crest', () => {
  assert.equal(europe.champions_league_2026_27.length, 36);
  for (const club of europe.champions_league_2026_27) checkFile(club, 'ucl');
});

test('todayâ€™s published fixtures resolve both badges regardless of competition category', () => {
  for (const category of ['ucl', 'championsleague', 'all']) {
    for (const team of ['Barcelona', 'Feyenoord', 'Stuttgart', 'Viking', 'Sporting', 'Galatasaray']) checkFile(team, category);
  }
});

test('European aliases and historical qualifiers retain their own identities', () => {
  for (const club of europe.teams) {
    for (const alias of club.aliases) assert.equal(checkFile(alias, 'all'), club.logo_path);
  }
  assert.notEqual(resolveTeamLogoPath('Sporting Braga', 'ucl'), resolveTeamLogoPath('Sporting', 'ucl'));
  assert.equal(resolveTeamLogoPath('Unknown Club', 'ucl'), null);
  assert.equal(resolveTeamLogoPath(null, 'ucl'), null);
});

test('existing domestic and World Cup crests continue to resolve', () => {
  for (const [team, category] of [['Arsenal', 'pl'], ['Inter', 'seriea'], ['Barcelona', 'laliga'], ['PSG', 'ligue1'], ['Stuttgart', 'bundesliga'], ['England', 'worldcup']]) checkFile(team, category);
});

test('Italy resolves for Nations League tips without World Cup qualification', () => {
  for (const category of ['other', 'all', 'props', 'worldcup', 'nationsleague']) {
    for (const name of ['Italy', 'Italia']) {
      assert.equal(checkFile(name, category), '/team-logos/national/italy.png');
    }
    assert.equal(checkFile('Turkey', category), '/team-logos/world-cup/turkiye.png');
  }
  assert.notEqual(resolveTeamLogoPath('Italy U21', 'other'), '/team-logos/national/italy.png');
});

test('Racing de Santander and AZ tip names resolve across competition categories', () => {
  for (const category of ['all', 'props', 'laliga', 'uel', 'football']) {
    for (const name of ['Racing de Santander', 'Racing Santander', 'Real Racing Club', 'Real Racing Club de Santander']) {
      assert.equal(checkFile(name, category), '/team-logos/la-liga/racing-santander.png');
    }
    for (const name of ['AZ Alkmaar', 'Az Alkmaar', 'AZ']) {
      assert.equal(checkFile(name, category), '/team-logos/europe/az-alkmaar.png');
    }
  }
  assert.notEqual(resolveTeamLogoPath('Jong AZ Alkmaar', 'all'), '/team-logos/europe/az-alkmaar.png');
});

test('Omonia and Benfica picks use the correct senior club crests', () => {
  for (const category of ['all', 'props', 'uel', 'ucl', 'football']) {
    for (const name of ['Omonia Nicosia', 'AC Omonia', 'Omonoia']) {
      assert.equal(checkFile(name, category), '/team-logos/europe/omonia-nicosia.png');
    }
    for (const name of ['Benfica', 'SL Benfica', 'S.L. Benfica', 'Benfica Lisbon']) {
      assert.equal(checkFile(name, category), '/team-logos/europe/benfica.png');
    }
  }
  assert.notEqual(resolveTeamLogoPath('Omonia Aradippou', 'all'), '/team-logos/europe/omonia-nicosia.png');
  assert.notEqual(resolveTeamLogoPath('Benfica B', 'all'), '/team-logos/europe/benfica.png');
});

test('all 36 Europa League clubs and common local spellings resolve to real badges', () => {
  assert.equal(europe.europa_league_2026_27.length, 36);
  for (const club of europe.europa_league_2026_27) checkFile(club, 'other');
  for (const [alias, canonical] of [['Sparta Praha','Sparta Prague'],['Lillestrom','Lillestrøm'],['Besiktas','Beşiktaş'],['Jagiellonia Bialystok','Jagiellonia Białystok']]) {
    assert.equal(checkFile(alias,'other'),checkFile(canonical,'other'));
  }
});
