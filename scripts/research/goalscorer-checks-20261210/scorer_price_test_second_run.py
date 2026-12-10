"""Second run of the registered goalscorer price test (docs/research/goalscorer-price-test-20261210.md). Totals only."""
import sys,json
from pathlib import Path
MAIN,PITCH,LINES,PRICES,OUT=[Path(a) for a in sys.argv[1:6]]
sys.path.insert(0,str(MAIN))
import goalscorer_v3 as V3, goalscorer_v3_price_test as PT
matches,outcome=PT.load(PITCH,LINES)
events=PT.read_events(PRICES)
allrows=[dict(r,y=outcome[(r["league"],r["fixture"],r["pid"])]) for r in V3.run(matches,V3.BOARD_VERSION)]
reg=[r for r in allrows if r["date"]>=PT.START]
pairs_reg,counts_reg=PT.join(events,reg)
rep=PT.report(pairs_reg)
ext=[r for r in allrows if r["date"]>="2025-12-01"]
pairs,counts=PT.join(events,ext)
key=lambda r:(r["league"],r["fixture"],r["pid"])
same=sorted(map(key,(r for r,_ in pairs if r["date"]>=PT.START)))==sorted(map(key,(r for r,_ in pairs_reg)))
power,probs=PT.implied(pairs)
trip=[(r,price,dict(r,p=q)) for (r,price),q in zip(pairs,probs)]
def stats(part):
    if not part: return dict(rows=0)
    rows=[t[0] for t in part]; market=[t[2] for t in part]; pp=[(t[0],t[1]) for t in part]
    m,k=V3.summary(rows),V3.summary(market)
    d=V3.paired_boot(rows,market)
    live=PT.book([(r,p) for r,p in pp if PT.would_bet(p,r["p"])])
    val=PT.book([(r,p) for r,p in pp if p*r["p"]-1>=0.08])
    ev=PT.book(pp,draws=400)
    pick=lambda b:{x:b.get(x) for x in ("bets","fixtures","wins","model_expected_wins","profit","roi","roi_low","roi_high","mean_price")}
    return dict(rows=len(rows),fixtures=len({(r["league"],r["fixture"]) for r in rows}),scorers=m["actual"],model_expected=m["expected"],
                logloss_model=round(m["logloss"],5),logloss_bookmaker=round(k["logloss"],5),diff=[round(x,5) for x in d],
                live_rule=pick(live),value_8pct=pick(val),every_row=pick(ev))
band=lambda p:"1 to 3.00" if p<=3 else "2 3.01-5.00" if p<=5 else "3 5.01-10.00" if p<=10 else "4 10.01-20.00" if p<=20 else "5 over 20"
out=dict(coverage_registered_window=counts_reg,coverage_from_dec_2025=counts,registered_window_pairs_unchanged_by_wider_join=same,
         registered_report=rep,power=round(power,3),
         windows={"B new: Dec 2025 to Feb 2026":stats([t for t in trip if t[0]["date"]<PT.START]),
                  "A seen: Mar 2026 on":stats([t for t in trip if t[0]["date"]>=PT.START]),"All":stats(trip)},
         by_league={lg:stats([t for t in trip if t[0]["league"]==lg]) for lg in sorted({t[0]["league"] for t in trip})},
         by_league_window_B={lg:stats([t for t in trip if t[0]["league"]==lg and t[0]["date"]<PT.START]) for lg in sorted({t[0]["league"] for t in trip})},
         by_price_band={b:stats([t for t in trip if band(t[1])==b]) for b in sorted({band(t[1]) for t in trip})})
json.dump(out,open(OUT,"w"),indent=1)
print("coverage",json.dumps(counts)); print("registered window unchanged by wider join:",same,"| power",round(power,3))
r=rep; print("REGISTERED RERUN rows",r["rows"],"fixtures",r["fixtures"],"model",round(r["model"]["logloss"],5),"book",round(r["bookmaker_margin_removed"]["logloss"],5),"diff",r["logloss_model_minus_bookmaker"],"live",json.dumps(r["live_rule"]))
def line(name,s):
    if not s.get("rows"): print(f"{name:28s} no rows"); return
    l,v,e=s["live_rule"],s["value_8pct"],s["every_row"]
    f=lambda b:f"{b['bets']}b {b['wins']}w roi {b['roi']} [{b.get('roi_low')},{b.get('roi_high')}]" if b["bets"] else "0 bets"
    print(f"{name:28s} rows {s['rows']:6d} fx {s['fixtures']:4d} sc {s['scorers']:4d} exp {s['model_expected']:7.1f} ll {s['logloss_model']} v {s['logloss_bookmaker']} diff {s['diff']} | live {f(l)} | val8 {f(v)} | all roi {e['roi']} [{e.get('roi_low')},{e.get('roi_high')}]")
for grp in ("windows","by_league","by_league_window_B","by_price_band"):
    print("==",grp)
    for k,s in out[grp].items(): line(k,s)
