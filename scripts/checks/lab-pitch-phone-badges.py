# Local render check (needs a running site): python3 scripts/checks/lab-pitch-phone-badges.py http://localhost:3000/fair-odds-lab [shot.png|-] [old]
# Fails when a pitch player's fair line wraps or a bookmaker line leaves its cell. W=360 sets the phone width.
import sys, json
from playwright.sync_api import sync_playwright
url=sys.argv[1]; shot=sys.argv[2] if len(sys.argv)>2 and sys.argv[2]!='-' else None; old=len(sys.argv)>3
JS = """() => {
  const out = {placed:0, wrappedFair:[], overflowBook:[], offField:[]};
  const field = document.querySelector('[data-pitch=shared]');
  if (!field) return {error:'no shared pitch'};
  const fr = field.getBoundingClientRect();
  for (const cell of field.querySelectorAll(':scope > div[data-side]')) {
    out.placed++;
    const name = cell.querySelector('button[aria-label]:not([popovertarget])')?.getAttribute('aria-label') || '?';
    const fair = [...cell.querySelectorAll('span')].find(s => /fairLine/.test(s.className));
    if (fair) { const kids=[...fair.children].map(k=>k.getBoundingClientRect()); if (kids.length>1 && Math.abs(kids[0].top-kids[kids.length-1].top) > 4) out.wrappedFair.push(name); }
    const book = [...cell.querySelectorAll('span')].find(s => /bookLine/.test(s.className));
    if (book) { const b = book.getBoundingClientRect(), c = cell.getBoundingClientRect();
      if (b.left < c.left-1 || b.right > c.right+1) out.overflowBook.push(name);
      if (b.left < fr.left || b.right > fr.right) out.offField.push(name); }
  }
  return out;
}"""
with sync_playwright() as p:
    b=p.chromium.launch(args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':int(__import__('os').environ.get('W','390')),'height':844})
    pg.goto(url, wait_until='networkidle', timeout=90000)
    pg.add_style_tag(content='[data-consent-banner]{display:none!important}')
    pg.wait_for_timeout(1500)
    if old: pg.add_style_tag(content='[class*=fairOur]{display:inline!important}[class*=fairLabel]{text-transform:none!important}[class*=fairLine]{flex-wrap:wrap!important;white-space:normal!important;gap:0 3px!important}')
    r=pg.evaluate(JS); print(json.dumps(r))
    if shot: pg.locator('[data-pitch=shared]').screenshot(path=shot)
    b.close()
    ok = 'error' not in r and r['placed']>=22 and not r['wrappedFair'] and not r['overflowBook'] and not r['offField']
    print('PASS' if ok else 'FAIL'); sys.exit(0 if ok else 1)
