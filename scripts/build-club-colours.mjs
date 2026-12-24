import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import sharp from 'sharp';

// Each club's own two colours, read from its crest when the site is built. Matchday paints an opened match with them.
const pale = '#e9eef1';
// Crests whose biggest colour is not the one fans know the club by.
const known = {
  'Aston Villa': ['#8a1240', '#94bee5'], Barcelona: ['#a50044', '#1f5fb5'], 'Bayer Leverkusen': ['#e32221', pale], 'Celta Vigo': ['#8ac3ee', '#e5254e'],
  'Coventry City': ['#59b2e6', pale], Elche: ['#0a8a3c', pale], Espanyol: ['#1b7fd0', pale], Freiburg: ['#d8232a', pale], Fulham: [pale, '#cc1f2f'],
  Ipswich: ['#2e5fc4', pale], Lazio: ['#87d8f7', pale], 'Manchester City': ['#6cabdd', '#e9c46a'], Monaco: ['#e2231a', pale], 'Newcastle United': [pale, '#41b6e6'],
  Nice: ['#d01c2f', pale], Osasuna: ['#d0142c', '#2a4f9e'], 'Real Betis': ['#0fa858', pale], 'Real Madrid': [pale, '#febe10'], Roma: ['#a3202f', '#f0bc42'],
  Toulouse: ['#7a3fc0', pale], 'Tottenham Hotspur': [pale, '#3d5bd9'], Valencia: ['#ee7d1b', pale], Villarreal: ['#ffe14d', '#1f6fb0'], 'Le Havre': ['#77b5dc', '#24427a'],
};

const hex = rgb => '#' + rgb.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
function hsl([r, g, b]) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min, l = (max + min) / 2;
  const h = !d ? 0 : max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, d ? d / (1 - Math.abs(2 * l - 1)) : 0, l];
}
export async function crestColours(file) {
  const { data } = await sharp(file).resize(64, 64, { fit: 'contain', background: { r: 0, g: 0, b: 0, alpha: 0 } }).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  const bins = Array.from({ length: 24 }, () => ({ n: 0, sum: [0, 0, 0] }));
  let solid = 0;
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 200) continue;
    solid++;
    const rgb = [data[i], data[i + 1], data[i + 2]], [h, s, l] = hsl(rgb);
    if (s < .35 || l < .1 || l > .9) continue;
    const bin = bins[Math.floor(h / 15) % 24], w = s * (1 - Math.abs(l - .45));
    bin.n += w; rgb.forEach((v, k) => { bin.sum[k] += v * w; });
  }
  const ranked = bins.map((bin, i) => ({ i, n: bin.n, rgb: bin.sum.map(v => v / (bin.n || 1)) })).sort((a, b) => b.n - a.n);
  const apart = (a, b) => Math.min(Math.abs(a - b), 24 - Math.abs(a - b));
  if (ranked[0].n < solid * .03) return [pale, pale];
  const second = ranked.find(r => r.n > solid * .03 && apart(r.i, ranked[0].i) > 2);
  return [hex(ranked[0].rgb), second ? hex(second.rgb) : pale];
}
export async function clubColours(root = process.cwd()) {
  const board = JSON.parse(fs.readFileSync(path.join(root, 'src/data/atlas-fixtures.json'), 'utf8')), out = {};
  for (const club of board.fixtures.flatMap(f => [f.home, f.away])) if (!out[club.name] && club.crest) out[club.name] = known[club.name] ?? await crestColours(path.join(root, 'public', club.crest));
  return Object.fromEntries(Object.entries(out).sort(([a], [b]) => a.localeCompare(b)));
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const colours = await clubColours();
  fs.writeFileSync('src/data/club-colours.json', JSON.stringify(colours).replaceAll('],"', '],\n"') + '\n');
  console.log(`Club colours: ${Object.keys(colours).length} clubs`);
}
