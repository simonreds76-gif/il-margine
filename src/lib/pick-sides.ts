export function pickSides(event: string) {
  const separator = /\s+(?:vs?\.?|versus|[–—-])\s+/i.exec(event);
  if (!separator) return { home:event.trim(), away:"", separator:"", start:-1 };
  return {
    home:event.slice(0, separator.index).trim(),
    away:event.slice(separator.index + separator[0].length).trim(),
    separator:separator[0], start:separator.index,
  };
}
