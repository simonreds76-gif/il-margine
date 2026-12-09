"""Bounded official pre-draw withdrawal fallback for unresolved paper fixtures.

No statistical outcomes or model changes. Only explicit official Withdrawals;
retirements and walkovers require exact-match evidence elsewhere. Unknown events,
ambiguous names, wrong edition or unavailable PDF parser remain unresolved.
"""
import calendar, hashlib, json, re, unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Verified official draw endpoints. Extend only with verified provider identities.
SOURCES = {
 ('ATP','brussels'):('https://www.protennislive.com/posting/{year}/7485/mds.pdf','brussels'),
 ('ATP','almaty'):('https://www.protennislive.com/posting/{year}/9410/mds.pdf','almaty'),
 ('WTA','osaka'):('https://wtafiles.wtatennis.com/pdf/draws/{year}/405/MDS.pdf','osaka'),
 ('WTA','ningbo'):('https://wtafiles.wtatennis.com/pdf/draws/{year}/2092/MDS.pdf','ningbo'),
}

def norm(s):
 return ' '.join(re.findall('[a-z0-9]+',unicodedata.normalize('NFKD',str(s)).encode('ascii','ignore').decode().lower()))

def edition_contains(text, day):
 # ATP and WTA official layouts, including the event's week (not release date).
 head=' '.join(text.split())[:450].lower()
 month=calendar.month_name[day.month].lower()
 patterns=[rf'{month}\s+(\d{{1,2}})\s*[-–—]\s*(\d{{1,2}})\s+{day.year}',
           rf'(\d{{1,2}})\s+{month}\s*[-–—]\s*(\d{{1,2}})\s+{month}\s+{day.year}']
 return any(int(m[1])<=day.day<=int(m[2]) for pattern in patterns if (m:=re.search(pattern,head)))

def withdrawn(text, player, all_names):
 # Do not scan seed lists, retirements, or a different draw section.
 parts=re.split(r'\bWithdrawals\b',text,flags=re.I)
 if len(parts)!=2:return False
 block=re.split(r'Retirements|Lucky Losers|Alternates|Round of|Seeded Players',parts[1],flags=re.I)[0]
 target=norm(player).split()
 if len(target)<2:return False
 for line in block.splitlines():
  # Published first-name initial/prefix followed by full surname.
  m=re.match(r'\s*([A-Za-z]{1,5})\.\s+(.+)',line)
  if not m:continue
  prefix=norm(m[1]);tail=norm(m[2]);surname=' '.join(target[1:])
  if not target[0].startswith(prefix) or not (tail==surname or tail.startswith(surname+' ')):continue
  candidates=all_names.get(surname,[]) if isinstance(all_names,dict) else all_names
  possible={norm(n) for n in candidates if (ts:=norm(n).split()) and ts[0].startswith(prefix) and ' '.join(ts[1:])==surname}
  if possible=={norm(player)}:return True
 return False

def collect(rows, cache, all_names, now=None):
 now=now or datetime.now(timezone.utc);cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
 name_index={}
 for name in all_names:
  parts=norm(name).split()
  if len(parts)>1:name_index.setdefault(' '.join(parts[1:]),set()).add(' '.join(parts))
 groups={};health={'checked_at':now.isoformat(),'documents':0,'resolutions':0,'unsupported_rows':0,'errors':[]};resolutions=[]
 for row in rows:
  try:day=datetime.fromisoformat(row['date'][:10]).date()
  except (KeyError,ValueError):continue
  if not 1 <= (now.date()-day).days <= 14:continue
  key=(str(row.get('tour','')).upper(),norm(row.get('tournament','')))
  if key in SOURCES:groups.setdefault((key,day.year,(day-timedelta(days=day.weekday())).isoformat()),[]).append(row)
  else:health['unsupported_rows']+=1
 for (key,year,week),group in list(groups.items())[:4]:
  url,marker=SOURCES[key];url=url.format(year=year);tag=f'{key[0]}-{key[1]}-{week}'
  meta_path=cache/(tag+'.json')
  try:
   try:meta=json.loads(meta_path.read_text()) if meta_path.exists() else {}
   except (ValueError,OSError):meta={}
   pdf=cache/(tag+'.pdf')
   if not pdf.exists() or meta.get('checked_date')!=now.date().isoformat() or hashlib.sha256(pdf.read_bytes()).hexdigest()!=meta.get('sha256'):
    import requests
    response=requests.get(url,timeout=8);response.raise_for_status();raw=response.content
    if not raw.startswith(b'%PDF') or len(raw)>2_000_000:raise ValueError('unexpected official draw response')
    import fitz
    with fitz.open(stream=raw,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
    if marker not in norm(text[:400]):raise ValueError('official event identity mismatch')
    pdf.write_bytes(raw);meta={'url':url,'sha256':hashlib.sha256(raw).hexdigest(),'text':text,'checked_date':now.date().isoformat(),'retrieved_at':now.isoformat()}
    temp=meta_path.with_suffix('.json.tmp');temp.write_text(json.dumps(meta),encoding='utf8');temp.replace(meta_path)
   if hashlib.sha256(pdf.read_bytes()).hexdigest()!=meta['sha256']:raise ValueError('draw evidence checksum mismatch')
   health['documents']+=1
   for row in group:
    day=datetime.fromisoformat(row['date'][:10]).date()
    if not edition_contains(meta['text'],day):continue
    names=[row.get('player',''),row.get('opponent','')]
    found=[n for n in names if withdrawn(meta['text'],n,name_index)]
    if found:
     resolutions.append({'players':names,'tour':key[0],'tournament':key[1],'from':day.isoformat(),'to':day.isoformat(),
       'outcome':'VOID','reason':'Official pre-draw withdrawal: '+', '.join(found),
       'source_url':url,'source_evidence_sha256':meta['sha256'],'reviewed_at':now.isoformat()})
  except Exception as exc:health['errors'].append({'event':tag,'reason':type(exc).__name__+': '+str(exc)[:150]})
 unique={json.dumps(r,sort_keys=True):r for r in resolutions};resolutions=list(unique.values());health['resolutions']=len(resolutions)
 (cache/'status.json').write_text(json.dumps(health,indent=2),encoding='utf8')
 return resolutions
