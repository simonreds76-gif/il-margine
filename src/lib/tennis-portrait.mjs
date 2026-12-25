import catalogue from '../data/tip-tennis-portraits.json' with { type: 'json' };

import own from '../data/atp-portraits.json' with { type: 'json' };
import recovered from '../../public/tennis-matchup/portraits.json' with { type: 'json' };

const words = value => String(value ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

// Resolve identity before considering whether a picture exists. A missing photo
// must never make us choose another player with the same surname.
import placeholders from '../data/tennis-portrait-placeholders.json' with { type: 'json' };
const blockedUrls = new Set(placeholders.urls);
const blockedHashes = new Set(placeholders.sha256);
export function safeTennisPortraitSource(src, sha256) {
  return src && !blockedUrls.has(String(src).split(/[?#]/)[0]) && !blockedHashes.has(sha256) ? src : null;
}
const sanitise = row => ({ ...row, src: safeTennisPortraitSource(row.src, row.sha256) });
const merged = new Map(catalogue.map(row => [words(row.name), sanitise(row)]));
// Explicit editorial fallbacks for archive players without an ID-linked photo.
// Use exact full names; a surname alone must never resolve to a namesake.
export function resolveAtlasPortraitFallback(name) {
  const row = merged.get(words(name));
  return row?.atlasFallback === true ? row.src : null;
}
for (const row of recovered) {
  // An absent/null legacy photo must not mask a verified Challenger portrait.
  // Never replace an existing verified portrait or expand surname matching.
  const key = words(row.name);
  if (!merged.has(key) || (!merged.get(key)?.src && row.src)) merged.set(key, sanitise(row));
}
// Our own copies of free photographs, kept by player id. They come before every photo on another site.
/** @returns {string | null} */
export const ownTennisPhoto = id => id && Object.hasOwn(own.players, id) ? `/players/atp/${id}.webp` : null;
for (const [id, names] of Object.entries(own.players)) for (const name of names) {
  const key = words(name), before = merged.get(key);
  // A player matched by his exact full name stays matched: he now gets our copy, not the outside photo.
  merged.set(key, { name: before?.name ?? name, src: ownTennisPhoto(id), own: id, ...(before?.atlasFallback === true ? { atlasFallback: true } : {}) });
}
// Two names of one player are still one player.
const single = rows => rows.length === 1 || (rows[0]?.own && rows.every(row => row.own === rows[0].own)) ? rows[0] : null;
export function resolveTennisPortrait(name, rows = [...merged.values()]) {
  rows = rows.map(sanitise);
  const query = words(name);
  if (!query) return null;
  const exact = rows.filter(row => words(row.name) === query);
  if (exact.length) return single(exact);
  const suffix = rows.filter(row => words(row.name).endsWith(` ${query}`));
  if (suffix.length) return single(suffix);
  const parts = query.split(' ');
  if (parts.length < 2) return null;
  const queries = [parts];
  // Editors and feeds also use surname-first notation: Tsitsipas S.,
  // Cerundolo J.M. and Donald Matthew. Require a unique identity across orders.
  for (let split = 1; split < parts.length; split++) {
    const tail = parts.slice(split);
    queries.push([...tail, ...parts.slice(0, split)]);
  }
  const candidates = rows.filter(row => queries.some(parts => {
    const full = words(row.name).split(' ');
    // Match the entire surname; expand given-name initials only. Reject partial
    // names that could belong to either sibling, even if only one has artwork.
    for (let split = 1; split < parts.length; split++) {
      const surname = parts.slice(split), given = parts.slice(0, split);
      if (full.length <= surname.length || full.slice(-surname.length).join(' ') !== surname.join(' ')) continue;
      const first = full.slice(0, -surname.length);
      const initials = given.length === 1 && given[0].length <= first.length && first.length > 1
        ? given[0].split('') : given;
      if (initials.length > first.length) continue;
      if (initials.every((token, i) => token.length === 1 ? first[i].startsWith(token) : first[i] === token)) return true;
    }
    return false;
  }));
  return single(candidates) ?? null;
}
