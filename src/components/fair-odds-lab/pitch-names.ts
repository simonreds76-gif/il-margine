const particle = /^(?:de|van|di|von|da|le|la|del|della|der|den|dos|das|do|el|al|ter|ten|mac|ben)$/i;
const suffix = /^(?:j[uú]nior|jr\.?)$/i;

/** The family name as a team sheet prints it: the surname with its particle. A single name stays whole. */
export function familyName(name: string) {
  const parts = name.trim().split(/\s+/);
  if (parts.length < 2) return parts.join(" ");
  let start = parts.length - 1;
  if (suffix.test(parts[start])) start -= 1;
  // The first word is always a given name, so "Ben White" is White and "Virgil van Dijk" is van Dijk.
  while (start > 1 && particle.test(parts[start - 1])) start -= 1;
  return parts.slice(start).join(" ");
}

/**
 * One rule for every name drawn on a pitch, so a line of three reads the same as a line of five.
 * Starters who share a family name get an initial; if that still cannot separate them they keep the full name.
 */
export function pitchLabels(names: string[]) {
  const full = names.map(name => name.trim().split(/\s+/).join(" "));
  const family = full.map(familyName);
  const shared = (labels: string[], i: number) => labels.filter(label => label.toLowerCase() === labels[i].toLowerCase()).length > 1;
  const initialled = full.map((name, i) => shared(family, i) && family[i] !== name ? `${name[0]}. ${family[i]}` : family[i]);
  return full.map((name, i) => shared(initialled, i) ? name : initialled[i]);
}
