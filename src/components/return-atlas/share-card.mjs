// The picture people post: one record, its sample and whether luck explains it.
import { luckBand, LUCK_MINIMUM } from './returns-core.mjs';

const signed = (value, digits = 1) => `${value > 0 ? '+' : ''}${value.toFixed(digits)}`;

export function shareCardContent({name, role, side, summary, view, scope}) {
  const when = role === 'all' ? '' : ` as ${role}`;
  return {
    title: name, scope, view,
    bet: side === 'opponent' ? `Betting against him${when}` : `Betting on him${when}`,
    roi: `${signed(summary.roi)}%`, tone: summary.roi >= 0 ? 'positive' : 'negative',
    stats: [['Bets', String(summary.bets)], ['Won–lost', `${summary.wins}–${summary.losses}`], ['Profit', `${signed(summary.profit)}u`], ['Wins vs expected', signed(summary.winsAbove)]],
    verdict: !summary.luck ? 'Too few bets to judge' : {inside:'Inside the luck range', above:'Above the luck range', below:'Below the luck range'}[summary.luck.position],
    footer: '1u per match at recorded odds. Past results, not a forecast. 18+',
  };
}

const COLOURS = {ground:'#0f1117', panel:'#141d27', line:'#2a3946', text:'#f1f5f9', muted:'#9fb0bd', positive:'#57d196', negative:'#f19789', band:'rgba(142,163,181,.2)'};

function fitted(context, text, weight, size, family, width) {
  let current = size;
  do { context.font = `${weight} ${current}px ${family}`; current -= 2; } while (context.measureText(text).width > width && current > 18);
  return text;
}

export function drawShareCard(canvas, content, rows, {logo, family = 'sans-serif'} = {}) {
  const width = 1200, height = 675, pad = 56, c = canvas.getContext('2d');
  canvas.width = width; canvas.height = height;
  const colour = COLOURS[content.tone];
  const text = (value, x, y, {weight = 400, size = 24, fill = COLOURS.text, align = 'left', max = width} = {}) => {
    c.fillStyle = fill; c.textAlign = align; c.textBaseline = 'alphabetic';
    c.fillText(fitted(c, value, weight, size, family, max), x, y);
  };
  c.fillStyle = COLOURS.ground; c.fillRect(0, 0, width, height);
  c.fillStyle = colour; c.fillRect(0, 0, width, 6);
  text(`RETURN ATLAS  ·  ${content.scope}`, pad, 74, {weight:600, size:22, fill:COLOURS.positive, max:640});
  if (logo) { const h = 58, w = logo.width * h / logo.height; c.globalCompositeOperation = 'lighten'; c.drawImage(logo, width - pad - w, 34, w, h); c.globalCompositeOperation = 'source-over'; }
  else text('ilmargine.bet', width - pad, 74, {weight:700, size:26, align:'right'});
  text(content.title, pad, 146, {weight:700, size:60, max:width - 2 * pad});
  text(content.bet, pad, 190, {size:26, max:width - 2 * pad});
  text(content.view, pad, 226, {size:22, fill:COLOURS.muted, max:width - 2 * pad});

  text(content.roi, pad, 356, {weight:700, size:104, fill:colour, max:390});
  text('ROI', pad + 4, 396, {size:24, fill:COLOURS.muted});
  text(content.verdict, pad + 4, 436, {weight:600, size:26, max:390});

  // Profit curve with the luck range behind it.
  const box = {x:470, y:262, w:width - pad - 470, h:206};
  c.fillStyle = COLOURS.panel; c.beginPath(); c.roundRect(box.x, box.y, box.w, box.h, 14); c.fill();
  let running = 0;
  const curve = [0, ...rows.map(row => running += row.profit)];
  const band = rows.length >= LUCK_MINIMUM ? [{low:0, high:0}, ...luckBand(rows)] : null;
  const values = [...curve, ...(band ?? []).flatMap(point => [point.low, point.high])];
  const low = Math.min(0, ...values), high = Math.max(0, ...values), span = high - low || 1;
  const x = i => box.x + 20 + (box.w - 40) * i / Math.max(1, curve.length - 1), y = value => box.y + 18 + (box.h - 36) * (high - value) / span;
  if (band) {
    c.fillStyle = COLOURS.band; c.beginPath();
    band.forEach((point, i) => i ? c.lineTo(x(i), y(point.high)) : c.moveTo(x(i), y(point.high)));
    for (let i = band.length - 1; i >= 0; i--) c.lineTo(x(i), y(band[i].low));
    c.closePath(); c.fill();
  }
  c.strokeStyle = COLOURS.line; c.lineWidth = 2; c.beginPath(); c.moveTo(box.x + 20, y(0)); c.lineTo(box.x + box.w - 20, y(0)); c.stroke();
  c.strokeStyle = colour; c.lineWidth = 4; c.lineJoin = 'round'; c.beginPath();
  curve.forEach((value, i) => i ? c.lineTo(x(i), y(value)) : c.moveTo(x(i), y(value))); c.stroke();
  c.fillStyle = COLOURS.text; c.beginPath(); c.arc(x(curve.length - 1), y(curve.at(-1)), 7, 0, 7); c.fill();
  text(band ? 'Profit after each bet. Shaded: what luck alone usually gives' : 'Profit after each bet', box.x + box.w, box.y + box.h + 30, {size:19, fill:COLOURS.muted, align:'right', max:box.w});

  const cell = (width - 2 * pad) / 4;
  content.stats.forEach(([label, value], i) => {
    text(value, pad + i * cell, 570, {weight:700, size:40, max:cell - 16});
    text(label, pad + i * cell, 600, {size:20, fill:COLOURS.muted, max:cell - 16});
  });
  c.strokeStyle = COLOURS.line; c.lineWidth = 1; c.beginPath(); c.moveTo(pad, 622); c.lineTo(width - pad, 622); c.stroke();
  text(content.footer, pad, 652, {size:19, fill:COLOURS.muted, max:760});
  text(content.link ?? 'ilmargine.bet/return-atlas', width - pad, 652, {weight:600, size:20, align:'right', max:320});
  return canvas;
}
