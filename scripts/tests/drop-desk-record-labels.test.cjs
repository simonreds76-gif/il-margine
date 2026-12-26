const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
// The public Drop Shot Desk record counts from the 5-hour Telegram window (27 Nov 2026), not a rolling 30 days.
const files=['src/app/drop-shot-desk/PaperReturnsPanel.tsx','src/app/drop-shot-desk/RollingRecord.tsx'];
const text=files.map(f=>fs.readFileSync(f,'utf8')).join('\n');
// Visible text only: string literals and JSX text, not the ?record=30d link values kept for old links.
const visible=text.replace(/record===?"(30d|sent30)"|"(30d|sent30)"\s*[:)]|changeRecord\([^)]*\)/g,'');
test('no rolling 30-day wording is left on the record',()=>{
  for (const old of ['30 days','· 30d','30d record','30-day','of 30 days']) assert.ok(!visible.includes(old),old);
});
test('the record says it runs since 27 Nov',()=>{
  assert.match(text,/Since 27 Nov/);
  assert.match(text,/since 27 Nov/);
});
