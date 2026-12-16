"""Local-only incumbent residual audit. No network, live routing or stake writes.

All variants and penalties are declared before evaluation; penalties are chosen
only on a preceding-year inner validation set using log loss, never betting ROI.
"""
from __future__ import annotations
import argparse,csv,hashlib,importlib.util,json,math,re,sys,unicodedata
from collections import Counter,defaultdict,deque
from datetime import date,timedelta
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit,logit

NAMES=['form30','form180','sets3','sets7','rest','return_after_layoff',
       'prior_retirement','history_missing','hand_matchup_residual','hand_unknown',
       'altitude_style','altitude_unknown_style','lag_venue_speed_style','speed_unknown_style']
BLOCKS={'temperature':[], 'state':list(range(8)), 'conditions':list(range(8,14)), 'joint':list(range(14))}
SPEC={'id':'incumbent-context-v1','declared':'2026-09-09','folds':[2022,2023,2024,2025],
      'training_start':2019,'history_warmup':2015,'penalties':[.01,.1,1.],
      'inner_validation':'preceding calendar year; log loss only; 14-day label embargo',
      'outer_validation':'expanding earlier years; 14-day label embargo',
      'estimator':'incumbent logit offset + ridge residual; temperature plus antisymmetric differences; no intercept',
      'max_temperature_correction':.5,'features':NAMES,'blocks':BLOCKS,
      'availability':'OnCourt exact dates; only dates strictly before prediction date',
      'state_definitions':'strength-adjusted Elo residual form, 30/180-day half-lives with 10-match prior; score-derived sets 3/7d; rest; exponential decay after >=28d layoff; prior loser retirement',
      'conditions_definitions':'handedness residual shrunk by 20 matches; clay venue altitude x serve-minus-return style; prior-calendar-year venue ace residual x style with 1000-point prior',
      'medical_caveat':'layoff is inactivity, not diagnosed injury; medical timeout and ball models not fitted without timestamped records',
      'model_selection':'no ROI selection; all candidates reported; multiple-comparison adjusted intervals',
      'bet_policy':'same existing registered historical Strict and Volume profile helper, including archived exclusions; not claimed as current live router parity',
      'automatic_promotion':False,'vintage_caveat':'reconstructed historical inputs, not archived contemporaneous forecasts; years previously examined'}

def read(p):
    with Path(p).open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def norm(s):return ' '.join(re.findall('[a-z0-9]+',unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower()))
def number(v):
    try:
        a=float(v);return a if math.isfinite(a) else None
    except (TypeError,ValueError):return None
def module(path,name):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
def digest(p):return {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}

def load_targets(root):
    rows=[];seen=set();audit=Counter();sources=[]
    for year in range(2019,2026):
        suffix='-vnext-v02-idclean' if year<2022 else ''
        path=root/'data/backtest'/f'backtest-results-{year}{suffix}.csv';sources.append(digest(path))
        for r in read(path):
            p=[number(r.get(k)) for k in ['our_prob','p_elo','p_serve_return','p_rank']]
            odds=[number(r.get(k)) for k in ['pinnacle_odds','pinnacle_odds_loser']]
            if r.get('has_pinnacle_odds')!='True' or any(x is None or not 0<x<1 for x in p):audit['missing_probability_or_price_flag']+=1;continue
            if any(x is None or not 1<x<=1000 for x in odds):audit['invalid_odds']+=1;continue
            if r.get('actual_winner')!=r.get('player1') or any(s in r.get('score','').upper() for s in ['RET','W/O','DEF','ABD']):audit['orientation_or_incomplete']+=1;continue
            ids=[r.get('player1_id'),r.get('player2_id')]
            if not all(ids) or ids[0]==ids[1]:audit['invalid_identity']+=1;continue
            d=date.fromisoformat(r['date'][:10]);key=(d.isoformat(),*sorted(ids))
            if key in seen:audit['duplicate']+=1;continue
            seen.add(key);swap=ids[0]>ids[1]
            rows.append({'date':d,'key':'|'.join(key),'ids':sorted(ids),'p':np.array([1-v for v in p] if swap else p),
                         'y':0 if swap else 1,'odds':odds[::-1] if swap else odds,'raw':r})
    return sorted(rows,key=lambda r:(r['date'],r['key'])),audit,sources

def load_history(root,tml,history_through=None):
    oncourt_sources=[digest(root/'data/oncourt'/name) for name in ['players_atp.csv','tours_atp.csv','games_atp.csv','stat_atp.csv']]
    history_through = history_through or date(2026,9,9)
    players={r['id']:r for r in read(root/'data/oncourt/players_atp.csv') if '/' not in r['name']}
    tours={r['id']:r for r in read(root/'data/oncourt/tours_atp.csv')};hands=defaultdict(set);sources=[]
    for p in sorted(tml.glob('*.csv')):
        if not re.fullmatch(r'20(1[5-9]|2[0-5])(_challenger)?\.csv',p.name):continue
        sources.append(digest(p))
        for r in read(p):
            for side in ['winner','loser']:
                hand=r.get(side+'_hand')
                if hand in ['L','R']:hands[(norm(r.get(side+'_name','')),r.get(side+'_ioc',''))].add(hand)
    hand={k:next(iter(hands[(norm(v['name']),v['country'])])) for k,v in players.items() if len(hands[(norm(v['name']),v['country'])])==1}
    hist=[];index={};seen=set();audit=Counter()
    for r in read(root/'data/oncourt/games_atp.csv'):
        ds=r.get('date','')[:10]
        if not '2015-01-01'<=ds<=history_through.isoformat():continue
        t=tours.get(r['tour_id'],{});rank=number(t.get('rank'));w,l=r['winner_id'],r['loser_id']
        if rank not in [1,2,3,4,5] or w not in players or l not in players or w==l:continue
        score=r.get('result','').upper()
        if not score or any(s in score for s in ['W/O','DEF','ABD','BYE']):continue
        key=(w,l,r['tour_id'],r['round_id'])
        if key in seen:audit['duplicate_history']+=1;continue
        seen.add(key)
        sets=re.findall(r'(\d+)-(\d+)',re.sub(r'\([^)]*\)','',score))
        m={'date':date.fromisoformat(ds),'w':w,'l':l,'tour':r['tour_id'],'name':t.get('name',''),'retired':'RET' in score,
           'sets':len(sets),'sf':t.get('court_id'),'stat':None}
        hist.append(m);index[key]=m
    statseen=set()
    for r in read(root/'data/oncourt/stat_atp.csv'):
        key=tuple(r[k] for k in ['winner_id','loser_id','tour_id','round_id']);m=index.get(key)
        if m is None:continue
        if key in statseen:m['stat']=None;audit['duplicate_stat']+=1;continue
        statseen.add(key);a=[]
        for side in ['w','l']:
            vals=[number(r.get(side+'_'+f)) for f in ['svpt','w1s','w2s','ace']]
            if any(v is None for v in vals):break
            pt,fw,sw,ace=vals
            if not(pt>0 and 0<=fw+sw<=pt and 0<=ace<=fw+sw):break
            a.append([pt,fw+sw,ace])
        if len(a)==2:m['stat']=a
    sources.extend(oncourt_sources)
    audit.update({'history_rows':len(hist),'history_with_stats':sum(m['stat'] is not None for m in hist),'known_hands':len(hand)})
    return sorted(hist,key=lambda m:(m['date'],m['tour'],m['w'],m['l'])),hand,audit,sources

class State:
    def __init__(self):
        self.elo=1500.;self.obs=deque();self.last=None;self.returned=None
    def ace_prior(self,d):
        # History updates use only the ace prior, not all 14 target features.
        while self.obs and (d-self.obs[0]['d']).days>730:self.obs.popleft()
        sv=aces=0.
        for o in self.obs:
            weight=2**(-(d-o['d']).days/90)
            sv+=weight*o['stats'][0];aces+=weight*o['stats'][4]
        return (aces+500*.06)/(sv+500)
    def prior(self,d,opp_hand):
        while self.obs and (d-self.obs[0]['d']).days>730:self.obs.popleft()
        f30=f180=n30=n180=0.;sets3=sets7=0.;hs=hn=0.;s=np.zeros(5)
        for o in self.obs:
            age=(d-o['d']).days
            assert age>0
            w30=2**(-age/30);w180=2**(-age/180)
            f30+=w30*o['res'];n30+=w30;f180+=w180*o['res'];n180+=w180
            if age<=3:sets3+=o['sets']
            if age<=7:sets7+=o['sets']
            if opp_hand and o['hand']==opp_hand:hs+=w180*o['res'];hn+=w180
            s+=2**(-age/90)*o['stats']
        sv,sw,rv,rw,aces=s
        style=(sw+500*.64)/(sv+500)-(rw+500*.36)/(rv+500)
        rest=min(180,(d-self.last).days if self.last else 180)
        comeback=math.exp(-(d-self.returned).days/21) if self.returned else 0.
        # First match after a long break as well as the early comeback window.
        comeback=max(comeback,float(self.last is not None and rest>=28))
        prior_ret=float(bool(self.obs) and self.obs[-1]['retired'] and rest<=30)
        x=[f30/(10+n30),f180/(10+n180),sets3/6,sets7/12,math.log1p(rest)/5,
           comeback,prior_ret,float(self.last is None),hs/(20+hn),float(opp_hand is None)]
        return np.array(x),style,(aces+500*.06)/(sv+500)

def build_features(targets,hist,hands,root,fixture_metadata=None):
    sys.path.insert(0,str(root/'scripts'))
    from _lib.clay_v3_tournament_map import TOURNAMENT_ALIAS,TOURNAMENT_VENUE,normalize_key
    from _lib.clay_v3_venues import VENUE_GEO
    def altitude(r):
        # Exact approved aliases only. Ambiguous cities and non-clay surfaces are unknown.
        if r['raw']['surface']!='Clay':return None
        key=TOURNAMENT_ALIAS.get(normalize_key(r['raw']['tournament']));v=VENUE_GEO.get(TOURNAMENT_VENUE.get(key))
        return v.altitude_m if v else None
    index=defaultdict(list)
    for m in hist:index[(m['date'],*sorted((m['w'],m['l'])))].append(m)
    states=defaultdict(State);venue=defaultdict(lambda:np.zeros(2));pos=0;audit=Counter()
    for r in targets:
        d=r['date']
        # Batch a whole historical date with frozen Elo; outcomes cannot alter
        # the residual baseline of another match played that same day.
        while pos<len(hist) and hist[pos]['date']<d:
            day=hist[pos]['date'];batch=[]
            while pos<len(hist) and hist[pos]['date']==day:batch.append(hist[pos]);pos+=1
            updates=[]
            for m in batch:
                a,b=states[m['w']],states[m['l']];p=float(expit((a.elo-b.elo)*math.log(10)/400))
                aces=[a.ace_prior(day),b.ace_prior(day)]
                updates.append((m,p,aces))
            for m,p,aces in updates:
                for j,(pid,opp,y) in enumerate([(m['w'],m['l'],1),(m['l'],m['w'],0)]):
                    st=states[pid];delta=y-(p if j==0 else 1-p);ss=np.zeros(5)
                    if m['stat']:
                        sv,sw,ace=m['stat'][j];rv,opp_sw,_=m['stat'][1-j];ss=np.array([sv,sw,rv,rv-opp_sw,ace])
                        venue[(norm(m['name']),m['sf'],day.year)]+=np.array([ace-aces[j]*sv,sv])
                    if st.last and (day-st.last).days>=28:st.returned=day
                    st.obs.append({'d':day,'res':delta,'sets':m['sets'],'stats':ss,'hand':hands.get(opp),'retired':m['retired'] and j==1})
                    st.last=day
                    if not m['retired']:st.elo+=24*delta
        a,b=(states[i] for i in r['ids']);sa,stylea,_=a.prior(d,hands.get(r['ids'][1]));sb,styleb,_=b.prior(d,hands.get(r['ids'][0]));diff=sa-sb;style=stylea-styleb
        # Fixture metadata may describe a later scheduled day; player history
        # always remains cut off at d, the prediction/price-capture date.
        alt=altitude(r);speed=None
        if fixture_metadata is None:
            matches=index.get((r.get('fixture_date',d),*r['ids']),[])
        else:
            matches=fixture_metadata.get(r['key'],[])
        if len(matches)==1:
            m=matches[0];numerator,denominator=venue[(norm(m['name']),m['sf'],d.year-1)]
            if denominator>0:speed=numerator/(1000+denominator)
        else:audit['target_ambiguous_or_no_exact_fixture']+=1
        r['x']=np.r_[diff,(alt/1000 if alt is not None else 0)*style,float(alt is None)*style,
                      (speed if speed is not None else 0)*style,float(speed is None)*style]
        r['last_input']=max(a.last or date.min,b.last or date.min).isoformat()
        assert r['last_input']<d.isoformat()
        audit['altitude_covered']+=int(alt is not None);audit['speed_covered']+=int(speed is not None)
        audit['both_hands']+=int(all(i in hands for i in r['ids']))
    return audit

def fit_residual(rows,indices,ridge):
    p=np.array([r['p'][0] for r in rows]);offset=logit(np.clip(p,1e-6,1-1e-6));y=np.array([r['y'] for r in rows])
    x=np.column_stack((offset,np.array([r['x'] for r in rows])[:,indices]));scale=np.sqrt(np.mean(x*x,axis=0));scale[scale<1e-9]=1;x=x/scale
    def fun(w):
        z=offset+x@w
        return np.mean(np.logaddexp(0,z)-y*z)+ridge*np.sum(w*w),x.T@(expit(z)-y)/len(y)+2*ridge*w
    res=minimize(fun,np.zeros(x.shape[1]),jac=True,method='L-BFGS-B',bounds=[(-.5*scale[0],.5*scale[0])]+[(-2,2)]*len(indices),options={'ftol':1e-12,'maxiter':500})
    if not res.success:raise RuntimeError(res.message)
    return {'indices':indices,'scale':scale.tolist(),'coef':res.x.tolist(),'ridge':ridge}
def predict(m,rows):
    o=logit(np.clip([r['p'][0] for r in rows],1e-6,1-1e-6));x=np.column_stack((o,np.array([r['x'] for r in rows])[:,m['indices']]))
    return expit(o+x/np.array(m['scale'])@np.array(m['coef']))
def logloss(rows,p):
    y=np.array([r['y'] for r in rows]);p=np.clip(p,1e-7,1-1e-7);return -y*np.log(p)-(1-y)*np.log1p(-p)
def quality(rows,p):
    y=np.array([r['y'] for r in rows]);p=np.asarray(p);ece=0.
    for low in np.arange(0,1,.1):
        use=(p>=low)&(p<low+.1)
        if use.any():ece+=use.mean()*abs(p[use].mean()-y[use].mean())
    return {'n':len(rows),'brier':float(np.mean((p-y)**2)),'log_loss':float(logloss(rows,p).mean()),'ece':float(ece)}
def paired(rows,p,q):
    y=np.array([r['y'] for r in rows]);diff=np.c_[(p-y)**2-(q-y)**2,logloss(rows,p)-logloss(rows,q)];blocks=defaultdict(lambda:np.zeros(3))
    for r,v in zip(rows,diff):blocks[r['date'].isocalendar()[:2]]+=np.r_[1,v]
    a=np.array(list(blocks.values()));rng=np.random.default_rng(20260909);z=a[rng.integers(0,len(a),(4000,len(a)))].sum(1);means=z[:,1:]/z[:,:1]
    return {'brier_delta':float(diff[:,0].mean()),'log_loss_delta':float(diff[:,1].mean()),'weekly_95pct':np.quantile(means,[.025,.975],axis=0).T.tolist(),
            'four_candidate_bonferroni_98_75pct':np.quantile(means,[.00625,.99375],axis=0).T.tolist()}
def policy(rows,p,v):
    raw=[]
    for r,prob in zip(rows,p):
        d=dict(r['raw']);d['our_prob']=str(prob if r['y'] else 1-prob);raw.append(d)
    picks,_=v._score_variant(next(x for x in v.VARIANTS if x.name=='baseline_current'),raw,{})
    return {k:v._summarize_picks([p for p in picks if p.profile==k]) for k in ['strict','volume_200_hard']}

def challenger_ablation(path):
    # Additional diagnostics reuse the already materialized raw features. ATP
    # coefficients are never transferred to Challenger or its live v2 router.
    raw=module(Path(__file__).with_name('tennis_raw_rebuild.py'),'raw_context_audit')
    rows=[]
    for line in path.read_text(encoding='utf8').splitlines():
        r=json.loads(line)
        if r['lane']!='Challenger':continue
        for k in ['date','available','asof']:r[k]=date.fromisoformat(r[k])
        rows.append(r)
    groups={'full':list(range(18)),'without_form':[i for i in range(18) if i!=12],
            'without_workload':[i for i in range(18) if i not in [13,14]],
            'without_inactivity':[i for i in range(18) if i!=15]}
    out=[]
    for year in [2023,2024,2025,2026]:
        cutoff=date(year,1,1)-timedelta(days=14);train=[r for r in rows if r['available']<cutoff];test=[r for r in rows if r['date'].year==year]
        preds={};models={}
        for name,indices in groups.items():
            models[name]=raw.train_model(train,indices);preds[name]=raw.predict(models[name],test)
        out.append({'year':year,'train':len(train),'test':len(test),'models':models,
                    'scores':{name:raw.evaluate(test,p)[0] for name,p in preds.items()},
                    'paired_vs_full':{name:raw.paired_quality(test,p,preds['full']) for name,p in preds.items() if name!='full'}})
    return {'scope':'raw research reconstruction, not historical Challenger ML v2; no ROI-selected change','folds':out}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--tml',type=Path,required=True);ap.add_argument('--raw-features',type=Path,required=True);ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'spec.json').write_text(json.dumps(SPEC,indent=2),encoding='utf8')
    targets,audit,sources=load_targets(a.root);print('incumbent rows',len(targets),flush=True)
    hist,hands,ha,ss=load_history(a.root,a.tml);audit.update(ha);sources+=ss;print('history',dict(ha),flush=True)
    audit.update(build_features(targets,hist,hands,a.root));print('features ready',dict(audit),flush=True)
    for name in ['_lib/clay_v3_tournament_map.py','_lib/clay_v3_venues.py','tennis-model-variants-shadow.py']:sources.append(digest(a.root/'scripts'/name))
    with (a.out/'features.jsonl').open('w',encoding='utf8') as f:
        for r in targets:f.write(json.dumps(r,default=lambda x:x.tolist() if isinstance(x,np.ndarray) else x.isoformat())+'\n')
    v=module(a.root/'scripts/tennis-model-variants-shadow.py','context_policy');folds=[];allrows=[];allp=defaultdict(list);frozen={}
    for year in SPEC['folds']:
        train=[r for r in targets if date(2019,1,1)<=r['date']<date(year,1,1)-timedelta(days=14)]
        inner=[r for r in train if r['date']<date(year-1,1,1)-timedelta(days=14)];valid=[r for r in train if r['date'].year==year-1]
        test=[r for r in targets if r['date'].year==year];pp={'incumbent':np.array([r['p'][0] for r in test])};models={}
        for name,indices in BLOCKS.items():
            scores=[]
            for ridge in SPEC['penalties']:
                model=fit_residual(inner,indices,ridge);scores.append(float(logloss(valid,predict(model,valid)).mean()))
            chosen=SPEC['penalties'][int(np.argmin(scores))];models[name]=fit_residual(train,indices,chosen);models[name]['inner_losses']=scores;pp[name]=predict(models[name],test)
        market=np.array([(1/r['odds'][0])/(1/r['odds'][0]+1/r['odds'][1]) for r in test]);pp['market']=market
        folds.append({'year':year,'train':len(train),'test':len(test),'scores':{n:quality(test,p) for n,p in pp.items()},
                      'policies':{n:policy(test,p,v) for n,p in pp.items() if n!='market'},'models':models})
        frozen[str(year)]=models;allrows+=test
        for name,p in pp.items():allp[name].extend(p.tolist())
        print('evaluated year',year,'train',len(train),'test',len(test),flush=True)
    allp={k:np.array(v) for k,v in allp.items()};aggregate={n:{'quality':quality(allrows,p),'policies':policy(allrows,p,v)} for n,p in allp.items() if n!='market'}
    aggregate['market']={'quality':quality(allrows,allp['market'])}
    comparisons={n:paired(allrows,p,allp['incumbent']) for n,p in allp.items() if n not in ['incumbent','market']}
    # Structural symmetry is verified on every target prediction for each fold.
    symmetry={}
    for year,models in frozen.items():
        rows=[r for r in targets if r['date'].year==int(year)];swapped=[dict(r,p=1-r['p'],x=-r['x'],y=1-r['y']) for r in rows]
        symmetry[year]={n:float(np.max(np.abs(predict(m,rows)+predict(m,swapped)-1))) for n,m in models.items()}
    assert max(x for d in symmetry.values() for x in d.values())<1e-12
    challenger=challenger_ablation(a.raw_features)
    report={'spec':SPEC,'audit':dict(audit),'sources':sources,'script':digest(Path(__file__)),'folds':folds,'aggregate':aggregate,'paired_vs_incumbent':comparisons,'symmetry_max_error':symmetry,'challenger':challenger,'decision':'RESEARCH_ONLY_NO_LIVE_WEIGHT_CHANGE'}
    (a.out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    (a.out/'frozen-fold-models.json').write_text(json.dumps(frozen,indent=2),encoding='utf8')
    with (a.out/'predictions.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.writer(f);w.writerow(['key','date','outcome',*allp]);w.writerows([r['key'],r['date'],r['y'],*(allp[n][i] for n in allp)] for i,r in enumerate(allrows))
    print(json.dumps({'aggregate':aggregate,'paired':comparisons},indent=2),flush=True)
if __name__=='__main__':main()
