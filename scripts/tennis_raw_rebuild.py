"""Local raw-match tennis reconstruction; no network, deployment or live model writes.

Fit separate ATP/Challenger models. TML/Sackmann event-start dates receive a
conservative completion embargo. Exact-date OnCourt results enter the next day.
Only outcome-available earlier labels train each fold. No ROI parameter search.
"""
from __future__ import annotations
import argparse, csv, hashlib, heapq, json, math, re, unicodedata
from collections import Counter, defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import numpy as np
from scipy.special import expit, logit
from sklearn.linear_model import LogisticRegression
from openpyxl import load_workbook

NAMES=['elo','surface_elo','lag_rank','rank_missing','serve','return','first_win','second_win',
       'first_in','ace','df','stats_support','form','workload14','workload28','inactivity','previous_tier','bo5_elo']
GROUPS={'elo_rank':list(range(4))+[17], 'serve_return':list(range(12))+[17], 'context':list(range(18))}
SPEC={'id':'raw-tennis-rebuild-v1','declared':'2026-09-09','warmup':'2018-2021',
 'folds':[2023,2024,2025,2026], 'first_training_year':2022,'separate_lanes':['ATP','Challenger'],
 'features':NAMES,'models':GROUPS,'elo_k':24,'surface_elo_k':28,'half_life_days':90,
 'stats_window_days':365,'other_surface_weight':.25,'point_prior':500,
 'TML_availability_days':{'Grand Slam or Masters':15,'other':8},'OnCourt_availability':'next date, strictly earlier than prediction day',
 'estimator':'L2 logistic regression C=.1, no intercept, mirrored examples, train RMS scaling',
 'bet_rule':{'min_ev':.05,'min_odds':1.5,'max_odds':6,'max_model_market_gap':.1,'stake':1},
 'market_blend':'75% no-vig market + 25% raw context, fixed in advance; diagnostic only',
 'no_automatic_promotion':True,'no_roi_optimization':True,
 'caveats':['Historical source vintages unavailable; this is retrospective reconstruction.',
 '2023-2025 were examined in prior research; chronology is protected, but these are not untouched holdouts.',
 'Tennis-data prices have no intraday capture timestamp and are separated from verified 2026 entries.',
 'Ranks come from historical TML records; lagged ranks expire after 90 days in ALL sources.',
 'Current Strict/Volume routing is not reproduced; strategies below share one fixed evaluation rule.']}

def read(p):
 with Path(p).open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def num(v):
 try:
  x=float(v);return x if math.isfinite(x) else None
 except (ValueError,TypeError):return None
def norm(v):return ' '.join(re.findall('[a-z0-9]+',unicodedata.normalize('NFKD',str(v)).encode('ascii','ignore').decode().lower()))
def parsedate(v):
 if isinstance(v,datetime):return v.date()
 if isinstance(v,date):return v
 s=str(v or '')
 try:return date.fromisoformat(s[:10]) if '-' in s else datetime.strptime(s[:8],'%Y%m%d').date()
 except ValueError:return None
def complete(score):return bool(score) and not any(x in score.upper() for x in ['RET','W/O','DEF','ABD','ABN','WALK','BYE'])
def surface(v):return {'I.hard':'Hard','Acrylic':'Hard'}.get(v,v)

def person_key(name,country):return 'person:'+norm(name)+':'+str(country).upper()

def fixture_key(m):
 if m['source']!='TML':return m['key']
 pair='|'.join(sorted((m['w'],m['l'])))
 return f"{m.get('source_key',m['key'])}:{m['date']}:{m['round']}:{hashlib.sha256(pair.encode()).hexdigest()[:16]}"

def birth_year(age,d):
 a=num(age)
 if a is not None and a>200:a/=1000
 return d.year-int(a) if a is not None and 12<=a<=60 else None

def match_player(record,profiles):
 """Exact name/country, or unique full-token subset with birth-year agreement."""
 name=norm(record['name']);country=record.get('country');dob=parsedate(record.get('birthdate'));tokens=set(name.split())
 candidates=[]
 for key,p in profiles.items():
  if country!=p['country']:continue
  exact=name==p['name']
  extended=len(tokens)>=2 and len(p['tokens'])>=2 and (tokens<=p['tokens'] or p['tokens']<=tokens)
  if not exact and not extended:continue
  years=p['years'];age_ok=bool(dob and years and abs(dob.year-np.median(list(years)))<=1)
  if exact and (not dob or not years or age_ok):candidates.append(key)
  elif age_ok and extended:candidates.append(key)
 return candidates[0] if len(candidates)==1 else None
def rowstats(r,p,oncourt=False):
 keys=['svpt','1stIn','1stWon','2ndWon','ace','df'] if not oncourt else ['svpt','fs','w1s','w2s','ace','df']
 a=[num(r.get(f'{p}_{k}')) for k in keys]
 if any(x is None for x in a):return None
 pt,first,fw,sw,ace,df=a
 if not (pt>0 and 0<=fw<=first<=pt and 0<=sw<=pt-first and 0<=ace<=fw+sw and 0<=df<=pt-first):return None
 return a

def load_matches(root,tml,prices,current=None):
 audit=Counter();matches=[];seen={};ident=defaultdict(set);sources=[];profiles={};raw_ids=defaultdict(set)
 paths=[tml/f'{year}{suffix}.csv' for year in range(2018,2026) for suffix in ['', '_challenger']]
 if current:paths += [current/name for name in ['2026.csv','2026_challenger.csv','ongoing_tourneys.csv','challenger_ongoing_tourneys.csv']]
 for p in paths:
   if not p.exists():continue
   sources.append({'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
   for r in read(p):
    d=parsedate(r.get('tourney_date'))
    if not d or d>date(2026,9,9) or not complete(r.get('score','')):audit['tml_incomplete_or_date']+=1;continue
    if r.get('tourney_level') not in ('A','M','G','F','C','D','250','500'):audit['tml_unknown_level']+=1;continue
    w,l=(person_key(r[side+'_name'],r.get(side+'_ioc','')) for side in ['winner','loser'])
    if w==l:audit['same_player']+=1;continue
    for side,key in [('winner',w),('loser',l)]:
     name=norm(r[side+'_name']);profile=profiles.setdefault(key,{'name':name,'tokens':set(name.split()),'country':r.get(side+'_ioc',''),'years':set()})
     yr=birth_year(r.get(side+'_age'),d)
     if yr:profile['years'].add(yr)
     raw_ids[r[side+'_id']].add(key)
    ident[norm(r['winner_name'])].add(w);ident[norm(r['loser_name'])].add(l)
    key=(d.isoformat(),tuple(sorted((norm(r['winner_name']),norm(r['loser_name'])))),r['round'])
    if key in seen:audit['tml_duplicate']+=1;continue
    m={'key':f"tml:{r['tourney_id']}:{r['match_num']}",'date':d,'available':d+timedelta(days=15 if r['tourney_level'] in ('G','M') else 8),'score':r['score'],
       'w':w,'l':l,'wn':r['winner_name'],'ln':r['loser_name'],'surface':surface(r['surface']),
       'lane':'Challenger' if r['tourney_level']=='C' else 'ATP','tour':r['tourney_name'],'round':r['round'],
       'bo5':int(r.get('best_of','3') or 3)==5,'ws':rowstats(r,'w'),'ls':rowstats(r,'l'),
       'wr':num(r.get('winner_rank')),'lr':num(r.get('loser_rank')),'minutes':num(r.get('minutes')) or 90,'source':'TML'}
    if m['surface'] not in ('Hard','Clay','Grass','Carpet'):audit['unknown_surface']+=1;continue
    seen[key]=m;matches.append(m)
 # Sackmann is a cross-check/fill source, never counted twice with TML.
 for p in sorted((root/'data/sackmann').glob('atp_matches*20*.csv')):
  if not any(str(y) in p.name for y in range(2022,2026)):continue
  sources.append({'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
  for r in read(p):
   d=parsedate(r.get('tourney_date'))
   if not d or not complete(r.get('score','')):continue
   key=(d.isoformat(),tuple(sorted((norm(r.get('winner_name')),norm(r.get('loser_name'))))),r['round'])
   m=seen.get(key)
   if not m:audit['sackmann_no_exact_match']+=1;continue
   if norm(m['wn'])!=norm(r['winner_name']):audit['source_outcome_conflict']+=1;m['conflict']=True;continue
   audit['sackmann_overlap_verified']+=1
   for side in ['w','l']:
    if m[side+'s'] is None:
     s=rowstats(r,side)
     if s is not None:m[side+'s']=s;audit['stats_filled_from_sackmann']+=1
 # Extend from full OnCourt history, retaining exact original identity keys.
 player_records={r['id']:r for r in read(root/'data/oncourt/players_atp.csv')}
 players={k:r['name'] for k,r in player_records.items()}
 tours={r['id']:r for r in read(root/'data/oncourt/tours_atp.csv')}
 courts={r['id']:surface(r['name']) for r in read(root/'data/oncourt/courts.csv')}
 by_country=defaultdict(dict)
 for key,p in profiles.items():by_country[p['country']][key]=p
 ocmap={pid:(match_player(r,by_country[r.get('country')]) or 'oc:'+pid) for pid,r in player_records.items() if '/' not in r['name']}
 audit['oncourt_name_country_birth_matched_players']=sum(v.startswith('person:') for v in ocmap.values())
 audit['tml_ids_assigned_to_multiple_names']=sum(len(v)>1 for v in raw_ids.values())
 pending={};ocseen=set();tml2026=defaultdict(list)
 for m in matches:
  if m['date'].year==2026:tml2026[(m['w'],m['l'],m['surface'],m['lane'])].append(m)
 def score_sets(s):return re.findall(r'\d+-\d+',re.sub(r'\([^)]*\)','',s))
 for r in read(root/'data/oncourt/games_atp.csv'):
  if not '2026-01-01'<=r.get('date','')[:10]<='2026-09-09':continue
  t=tours.get(r['tour_id'],{});name=t.get('name','');rank=num(t.get('rank'))
  if 'challenger' in name.lower():lane='Challenger'
  elif rank in (2,3,4,5) and not any(s in name.lower() for s in ['futures','itf','m15','m25']):lane='ATP'
  else:continue
  if not complete(r['result']):audit['oncourt_incomplete']+=1;continue
  d=parsedate(r['date']);w,l=r['winner_id'],r['loser_id'];key=(w,l,r['tour_id'],r['round_id'])
  if w not in ocmap or l not in ocmap:audit['oncourt_non_singles_or_missing_player']+=1;continue
  if key in ocseen:audit['oncourt_duplicate']+=1;continue
  ocseen.add(key)
  if w not in players or l not in players or w==l:continue
  sf=courts.get(t.get('court_id'))
  if sf not in ('Hard','Clay','Grass','Carpet'):continue
  m={'key':f"oc:{r['tour_id']}:{r['round_id']}:{w}:{l}",'date':d,'available':d+timedelta(days=1),'w':ocmap[w],'l':ocmap[l],
     'wn':players[w],'ln':players[l],'surface':sf,'lane':lane,'tour':name,'round':r['round_id'],'bo5':rank==4 and int(r['round_id'])>=4,
     'ws':None,'ls':None,'wr':None,'lr':None,'minutes':90,'source':'OnCourt','oc_w':w,'oc_l':l,'oc_tour':r['tour_id']}
  candidates=[t for t in tml2026.get((m['w'],m['l'],sf,lane),[]) if t['date']<=d<=t['available']]
  if len(candidates)==1 and not candidates[0].get('oc_tour') and score_sets(candidates[0]['score'])==score_sets(r['result']):
   target=candidates[0];m['ws']=target['ws'];m['ls']=target['ls'];m['wr']=target['wr'];m['lr']=target['lr'];m['tml_key']=target['key'];m['tml_date']=target['date'];target.update(m);m=target;audit['tml_2026_oncourt_overlap']+=1
  elif candidates:
   audit['tml_2026_ambiguous_overlap']+=1
   for t in candidates:t['conflict']=True
   continue
  else:matches.append(m)
  pending[key]=m
 statseen=set()
 for r in read(root/'data/oncourt/stat_atp.csv'):
  key=tuple(r[k] for k in ['winner_id','loser_id','tour_id','round_id']);m=pending.get(key)
  if m:
   if key in statseen:audit['duplicate_stat_key']+=1;m['stat_conflict']=True
   statseen.add(key)
   for side in ['w','l']:
    s=rowstats(r,side,True)
    if s is not None:m[side+'s']=s
 for m in matches:
  if m.get('stat_conflict'):m['ws']=m['ls']=None
 matches=[m for m in matches if not m.get('conflict')]
 audit['raw_matches']=len(matches);audit['both_stats']=sum(m['ws'] is not None and m['ls'] is not None for m in matches)
 # 2026 recorded entry odds: exact OnCourt tour, pair, round AND date, no fuzzy joins here.
 ocindex=defaultdict(list)
 for m in matches:
  if m['source']=='OnCourt':ocindex[(m['oc_tour'],m['round'],tuple(sorted((m['oc_w'],m['oc_l']))),m['date'].isoformat())].append(m)
 for lane in ['atp','challenger']:
  for r in read(prices/f'ml-real-scored-{lane}.csv'):
   if r['publication_timing_quality']!='verified_prestart':audit['quote_timing_excluded']+=1;continue
   key=(r['tour_id'],r['round_id'],tuple(sorted((r['player1_id'],r['player2_id']))),r['match_date'])
   candidates=ocindex.get(key,[])
   if len(candidates)!=1:audit['quote_identity_or_date_unmatched']+=1;continue
   m=candidates[0]
   if r['actual_winner_id']!=m['oc_w']:audit['quote_outcome_conflict']+=1;continue
   o=[float(r['ml_odds1']),float(r['ml_odds2'])];c=[num(r['close_ml_odds1']),num(r['close_ml_odds2'])]
   if r['player1_id']!=m['oc_w']:o.reverse();c.reverse()
   m['odds_wl']=o;m['close_wl']=c;m['clv_eligible']=r['clv_eligible']=='1';m['publication_at']=r['publication_at'];m['kickoff']=r['kickoff_iso'];m['price_source']='Pinnacle verified prestart'
   m['asof']=min(m['date'],parsedate(r['publication_at']))
   audit['verified_2026_price_join']+=1
 audit['tml_2026_without_exact_oncourt']=sum(m['source']=='TML' and m['date'].year==2026 for m in matches)
 for p in [*(root/'data/oncourt'/name for name in ['players_atp.csv','tours_atp.csv','courts.csv','games_atp.csv','stat_atp.csv']),*(prices/f'ml-real-scored-{lane}.csv' for lane in ['atp','challenger'])]:
  sources.append({'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
 return matches,ident,audit,sources

def attach_xlsx(root,matches,audit,sources):
 # Exact surname + first-initial names only, unique match within event window;
 # never pick the first fuzzy match. TML may use multi-part surnames.
 def aliases(name):
  a=norm(name).split();return {' '.join(a[i:])+' '+a[0][0] for i in range(1,len(a))} if len(a)>1 else set()
 index=defaultdict(list)
 for m in matches:
  if m['source']!='TML' or m['lane']!='ATP' or m['date'].year<2021:continue
  for w in aliases(m['wn']):
   for l in aliases(m['ln']):index[(w,l)].append(m)
 for year in range(2022,2026):
  path=root/'data/backtest'/f'atp-{year}.xlsx';sources.append({'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
  wb=load_workbook(path,read_only=True,data_only=True);sheet=wb.active;it=sheet.values;headers=next(it)
  for values in it:
   r=dict(zip(headers,values));d=parsedate(r.get('Date'));ow=num(r.get('PSW'));ol=num(r.get('PSL'))
   if not d or ow is None or ol is None or min(ow,ol)<=1: audit['xlsx_missing_prices']+=1;continue
   cand=[m for m in index.get((norm(r.get('Winner')),norm(r.get('Loser'))),[]) if m['date']<=d<=m['available'] and m['surface']==surface(r.get('Surface'))]
   if len(cand)!=1:audit['xlsx_ambiguous_or_unmatched']+=1;continue
   m=cand[0]
   if 'odds_wl' in m:audit['xlsx_duplicate_quote']+=1;continue
   m['odds_wl']=[ow,ol];m['close_wl']=[None,None];m['clv_eligible']=False;m['price_source']='Tennis-data historical PSW/PSL';audit['xlsx_price_join']+=1
  wb.close()

class State:
 def __init__(self):
  self.elo=1500.;self.se=defaultdict(lambda:1500.);self.obs=deque();self.rank=None;self.rank_day=None;self.last=None;self.tier=0
 def summary(self,d,sf):
  while self.obs and (d-self.obs[0]['d']).days>365:self.obs.popleft()
  sums=np.zeros(10);form=0.;fw=0.;n14=n28=0
  for o in self.obs:
   age=(d-o['d']).days
   if age<=14:n14+=1
   if age<=28:n28+=1
   weight=2**(-age/90)*(1 if sf==o['sf'] else .25)
   form+=weight*o['form'];fw+=weight
   sums+=weight*o['stats']
  sv,rv,adj_s,adj_r,fi,firstwin,secondpt,secondwin,ace,df=sums
  return np.array([.62+adj_s/(sv+500),.38+adj_r/(rv+500),
   (firstwin+300*.72)/(fi+300),(secondwin+300*.52)/(secondpt+300),
   (fi+500*.62)/(sv+500),(ace+500*.06)/(sv+500),(df+500*.03)/(sv+500),
   math.log1p(sv)/8,form/(fw+10),n14/5,n28/10,
   math.log1p(min(180,(d-self.last).days if self.last else 180))/5,self.tier])

def build_features(matches):
 states=defaultdict(State);queue=[];out=[];serial=0
 def update(m,d):
  a,b=states[m['w']],states[m['l']];pa,pb=m['_pre_s'];elo=expit((a.elo-b.elo)*math.log(10)/400);sea=expit((a.se[m['surface']]-b.se[m['surface']])*math.log(10)/400)
  a.elo+=24*(1-elo);b.elo-=24*(1-elo);a.se[m['surface']]+=28*(1-sea);b.se[m['surface']]-=28*(1-sea)
  for own,opp,s,o,y,rank in [(a,b,m['ws'],m['ls'],1,m['wr']),(b,a,m['ls'],m['ws'],0,m['lr'])]:
   stats=np.zeros(10);opp_pre=pb if y else pa
   if s is not None and o is not None:
    sv,fi,fwon,swon,ace,df=s;rv=o[0];rw=rv-o[2]-o[3]
    stats=np.array([sv,rv,fwon+swon-(1-opp_pre[1])*sv,rw-(1-opp_pre[0])*rv,fi,fwon,sv-fi,swon,ace,df])
   own.obs.append({'d':d,'sf':m['surface'],'stats':stats,'form':y-(m['_elo_pre'] if y else 1-m['_elo_pre'])})
   if rank is not None and 0<rank<=5000:own.rank=rank;own.rank_day=d
   own.last=d;own.tier=1 if m['lane']=='ATP' else 0
 for m in sorted(matches,key=lambda m:(m.get('asof',m['date']),m['key'])):
  d=m.get('asof',m['date'])
  # Strictly earlier availability. Today's results never enter today's forecasts.
  while queue and queue[0][0]<d:
   av,_,prior=heapq.heappop(queue);update(prior,av)
  a,b=states[m['w']],states[m['l']];sa,sb=a.summary(d,m['surface']),b.summary(d,m['surface']);elo=(a.elo-b.elo)/400;se=(a.se[m['surface']]-b.se[m['surface']])/400
  def rank(s):return s.rank if s.rank_day and (d-s.rank_day).days<=90 else None
  ra,rb=rank(a),rank(b)
  rankdiff=math.log(rb/ra) if ra and rb else 0
  x=[elo,se,rankdiff,float(ra is None)-float(rb is None),*(sa-sb),elo*int(m['bo5'])]
  assert len(x)==len(NAMES)
  swap=m['w']>m['l'];f={k:v for k,v in m.items() if k not in ['ws','ls']}
  f['source_key']=m['key'];f['key']=fixture_key(m)
  f.update({'asof':d,'x':[-v for v in x] if swap else x,'y':0 if swap else 1,'p1':m['l'] if swap else m['w'],
      'p2':m['w'] if swap else m['l'],'elo_prob':float(expit(math.log(10)*(-elo if swap else elo))),
      'both_stats_support':min(sa[7],sb[7]),'last_input_available':max((a.last or date.min),(b.last or date.min)).isoformat()})
  if 'odds_wl' in m:f['odds']=m['odds_wl'][::-1] if swap else m['odds_wl'];f['close']=m['close_wl'][::-1] if swap else m['close_wl']
  out.append(f);m['_pre_s']=(sa,sb);m['_elo_pre']=float(expit(math.log(10)*elo));heapq.heappush(queue,(m['available'],serial,m));serial+=1
 return out

def train_model(rows,indices):
 x=np.array([r['x'] for r in rows])[:,indices];y=np.array([r['y'] for r in rows]);scale=np.sqrt(np.mean(x*x,axis=0));scale[scale<1e-8]=1
 clf=LogisticRegression(C=.1,fit_intercept=False,max_iter=500,solver='lbfgs')
 clf.fit(np.concatenate([x/scale,-x/scale]),np.concatenate([y,1-y]))
 return {'indices':indices,'scale':scale.tolist(),'coef':clf.coef_[0].tolist()}
def predict(model,rows):
 x=np.array([r['x'] for r in rows])[:,model['indices']]
 return expit((x/np.array(model['scale']))@np.array(model['coef']))

def paired_quality(rows,candidate,baseline):
 """Candidate minus comparator, calendar-week clustered uncertainty."""
 y=np.array([r['y'] for r in rows]);p=np.clip(candidate,1e-7,1-1e-7);q=np.clip(baseline,1e-7,1-1e-7)
 differences=np.column_stack(((p-y)**2-(q-y)**2,-y*np.log(p/q)-(1-y)*np.log((1-p)/(1-q))))
 blocks=defaultdict(lambda:np.zeros(3))
 for r,diff in zip(rows,differences):blocks[r['date'].isocalendar()[:2]]+=np.r_[1.,diff]
 result={'n':len(rows),'brier_delta':float(differences[:,0].mean()),'log_loss_delta':float(differences[:,1].mean()),'negative_is_better':True}
 if len(blocks)>=8:
  a=np.array(list(blocks.values()));rng=np.random.default_rng(909);z=a[rng.integers(0,len(a),(1000,len(a)))].sum(1)
  result['delta_95pct']=np.quantile(z[:,1:]/z[:,:1],[.025,.975],axis=0).T.tolist()
 return result

def evaluate(rows,probs):
 p=np.clip(probs,1e-7,1-1e-7);y=np.array([r['y'] for r in rows]);ll=-(y*np.log(p)+(1-y)*np.log1p(-p));b=(p-y)**2
 ece=0
 for low in np.arange(0,1,.1):
  mask=(p>=low)&(p<low+.1)
  if mask.any():ece+=mask.mean()*abs(y[mask].mean()-p[mask].mean())
 result={'matches':len(rows),'log_loss':float(ll.mean()),'brier':float(b.mean()),'ece':float(ece),'bets':0,'wins':0,'losses':0,'pnl':0.,'clv_n':0,'clv_mean_pct':None}
 blocks=defaultdict(lambda:[0.,0.]);clvs=[];picks=[];limits=SPEC['bet_rule']
 for r,prob in zip(rows,p):
  if 'odds' not in r:continue
  odds=np.array(r['odds']);market=(1/odds[0])/(1/odds[0]+1/odds[1]);ev=np.array([prob,1-prob])*odds-1;side=int(ev.argmax())
  if ev[side]<limits['min_ev'] or abs(prob-market)>limits['max_model_market_gap'] or not limits['min_odds']<=odds[side]<=limits['max_odds']:continue
  win=(side==0)==bool(r['y']);profit=float(odds[side]-1) if win else -1.
  result['bets']+=1;result['wins']+=int(win);result['losses']+=int(not win);result['pnl']+=profit
  week=r['date'].isocalendar()[:2];blocks[week][0]+=1;blocks[week][1]+=profit
  close=r.get('close',[None,None])[side]
  if r.get('clv_eligible') and close and close>1:clvs.append(100*(odds[side]/close-1))
  picks.append({'key':r['key'],'date':r['date'].isoformat(),'side':side,'odds':float(odds[side]),'p':float(prob if side==0 else 1-prob),'won':bool(win),'pnl':profit})
 result['roi_pct']=100*result['pnl']/result['bets'] if result['bets'] else None
 result['clv_n']=len(clvs);result['clv_mean_pct']=float(np.mean(clvs)) if clvs else None
 result['roi_95pct']=None
 if len(blocks)>=8:
  a=np.array(list(blocks.values()));rng=np.random.default_rng(909);z=a[rng.integers(0,len(a),(1000,len(a)))].sum(1)
  result['roi_95pct']=np.quantile(100*z[:,1]/z[:,0],[.025,.975]).tolist()
 return result,picks

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--tml',type=Path,required=True);ap.add_argument('--tml-current',type=Path);ap.add_argument('--out',type=Path,required=True);ap.add_argument('--features-only',action='store_true');ap.add_argument('--reuse-features',action='store_true',help='Re-evaluate the existing, explicitly selected local features.jsonl; does not rebuild inputs.');a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 (a.out/'spec.json').write_text(json.dumps(SPEC,indent=2),encoding='utf8')
 if a.reuse_features:
  metadata=json.loads((a.out/'sources.json').read_text(encoding='utf8'));audit=metadata['audit'];sources=metadata['sources'];safe=[]
  for line in (a.out/'features.jsonl').read_text(encoding='utf8').splitlines():
   r=json.loads(line)
   for key in ['date','available','asof']:r[key]=parsedate(r[key])
   assert len(r['x'])==len(NAMES) and all(num(v) is not None for v in r['x'])
   safe.append(r)
 else:
  matches,ident,audit,sources=load_matches(a.root,a.tml,a.out/'prices',a.tml_current);attach_xlsx(a.root,matches,audit,sources)
  print('Input audit:',dict(audit),flush=True)
  rows=build_features(matches);safe=[r for r in rows if r['date']>=date(2022,1,1)]
  with (a.out/'features.jsonl').open('w',encoding='utf8') as f:
   for r in safe:f.write(json.dumps(r,default=str,separators=(',',':'))+'\n')
  (a.out/'sources.json').write_text(json.dumps({'audit':dict(audit),'sources':sources},indent=2),encoding='utf8')
 assert all(r['last_input_available']<r['asof'].isoformat() for r in safe)
 assert len({r['key'] for r in safe})==len(safe), 'Ambiguous fixture keys must be repaired before evaluation'
 if a.features_only:return
 folds=[];frozen={};all_picks=[];paired=defaultdict(list)
 for year in SPEC['folds']:
  for lane in SPEC['separate_lanes']:
   test=[r for r in safe if r['lane']==lane and r['date'].year==year]
   cutoff=min(date(year,1,1),min((r['asof'] for r in test),default=date(year,1,1)))
   train=[r for r in safe if r['lane']==lane and r['available']<cutoff]
   if not train or not test:continue
   models={name:train_model(train,cols) for name,cols in GROUPS.items()};frozen[f'{year}:{lane}']=models
   pp={'elo_baseline':np.array([r['elo_prob'] for r in test]),**{name:predict(model,test) for name,model in models.items()}}
   scores={name:evaluate(test,p)[0] for name,p in pp.items()};priced=[i for i,r in enumerate(test) if 'odds' in r]
   pricescores={};comparisons={f'{name}_vs_elo_rank':paired_quality(test,p,pp['elo_rank']) for name,p in pp.items() if name in ['serve_return','context']}
   if priced:
    pr=[test[i] for i in priced];market=np.array([(1/r['odds'][0])/(1/r['odds'][0]+1/r['odds'][1]) for r in pr])
    qp={name:p[priced] for name,p in pp.items()};qp['market']=market;qp['market75_context25']=.75*market+.25*qp['context']
    for name,p in qp.items():
     metrics,picks=evaluate(pr,p);pricescores[name]=metrics
     all_picks.extend({**pick,'model':name,'year':year,'lane':lane} for pick in picks)
     if name!='market':comparisons[f'priced_{name}_vs_market']=paired_quality(pr,p,market)
    for i,r in enumerate(pr):paired[f'{year}:{lane}'].append({'key':r['key'],'y':r['y'],**{k:float(p[i]) for k,p in qp.items()}})
   assert max(r['available'] for r in train)<min(r['asof'] for r in test)
   coverage={'rows':len(test),'priced':len(priced),'oncourt_without_tml_overlap':sum(r['source']=='OnCourt' and 'tml_key' not in r for r in test),
       'cold_player_rows':int(sum(r['both_stats_support']==0 for r in test)),'rank_missing_rows':int(sum(r['x'][3]!=0 or r['x'][2]==0 for r in test))}
   fold={'year':year,'lane':lane,'train_n':len(train),'train_latest_outcome':max(r['available'] for r in train).isoformat(),'test_first_asof':min(r['asof'] for r in test).isoformat(),'coverage':coverage,'scores':scores,'priced':pricescores,'paired_comparisons':comparisons}
   folds.append(fold);print(year,lane,'train',len(train),'test',len(test),'priced',len(priced),'context',scores['context'],flush=True)
 report={'spec':SPEC,'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'features_sha256':hashlib.sha256((a.out/'features.jsonl').read_bytes()).hexdigest(),'audit':dict(audit),'folds':folds,'verdict':'RESEARCH_COMPLETE_NOT_PROMOTED','generated':datetime.now(timezone.utc).isoformat()}
 (a.out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf8');(a.out/'frozen-models.json').write_text(json.dumps(frozen,indent=2),encoding='utf8');(a.out/'paired-predictions.json').write_text(json.dumps(paired),encoding='utf8')
 with (a.out/'picks.csv').open('w',newline='',encoding='utf8') as f:
  wr=csv.DictWriter(f,fieldnames=list(all_picks[0]));wr.writeheader();wr.writerows(all_picks)
 lines=['# Raw tennis rebuild — 9 September 2026','','Local raw-feature reconstruction, separate ATP and Challenger fits. Fixed models and betting rule; no live routing changes.','',
 '| Year | Lane | Model | Priced matches | Brier | Log loss | Bets | W/L | ROI | CLV |','|---|---|---|---:|---:|---:|---:|---|---:|---:|']
 for fold in folds:
  for name,s in fold['priced'].items():
   roi='—' if s['roi_pct'] is None else f"{s['roi_pct']:+.1f}%";clv='—' if s['clv_mean_pct'] is None else f"{s['clv_mean_pct']:+.2f}% (n={s['clv_n']})"
   lines.append(f"| {fold['year']} | {fold['lane']} | {name} | {s['matches']} | {s['brier']:.5f} | {s['log_loss']:.5f} | {s['bets']} | {s['wins']}/{s['losses']} | {roi} | {clv} |")
 lines+=['','## Raw features versus fitted Elo/rank baseline','','Negative Brier difference is better. Intervals use calendar-week blocks; they are not adjusted for testing several candidates.','',
         '| Year | Lane | Model | Outcome matches | Brier delta | 95% interval |','|---|---|---|---:|---:|---|']
 for fold in folds:
  for name in ['serve_return','context']:
   c=fold['paired_comparisons'][name+'_vs_elo_rank'];ci=c.get('delta_95pct',[[None,None]])[0]
   lines.append(f"| {fold['year']} | {fold['lane']} | {name} | {c['n']} | {c['brier_delta']:+.5f} | {ci} |")
 lines+=['','2022–2025 ATP odds are historical PSW/PSL, without intraday timestamps. 2026 prices require verified pre-start entries and exact outcome joins. Closing-price scoring is distinct from executable entry-price evidence.','',
 'No 2022–2025 Challenger bookmaker odds were fabricated; its historical evaluation is probability accuracy across all eligible matches.','',
 'Source availability, missing statistics and identity exclusions are in sources.json. Features, fitted coefficients, per-pick returns and fold predictions are retained locally for reproducibility.','',*SPEC['caveats']]
 (a.out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
if __name__=='__main__':main()
