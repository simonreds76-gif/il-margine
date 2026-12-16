import copy
import sys
import unittest
from datetime import date
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent.parent if Path(__file__).resolve().parent.name=='tests' else Path(__file__).resolve().parent))
import tennis_context_audit as a

class ContextIntegrity(unittest.TestCase):
    def test_fit_obeys_swap_symmetry(self):
        rng=np.random.default_rng(19);rows=[]
        for i in range(120):
            p=float(rng.uniform(.1,.9));rows.append({'p':np.array([p]*4),'x':rng.normal(size=14),'y':int(rng.random()<p)})
        model=a.fit_residual(rows,list(range(14)),.1)
        swapped=[dict(r,p=1-r['p'],x=-r['x'],y=1-r['y']) for r in rows]
        np.testing.assert_allclose(a.predict(model,rows)+a.predict(model,swapped),1,atol=1e-12)

    def test_fit_is_invariant_to_mirroring_training_records(self):
        rng=np.random.default_rng(31)
        rows=[{'p':np.repeat(rng.uniform(.2,.8),4),'x':rng.normal(size=14),'y':i%2} for i in range(100)]
        mirror=[dict(r,p=1-r['p'],x=-r['x'],y=1-r['y']) for r in rows]
        x=a.fit_residual(rows,[0,2,4],.1);y=a.fit_residual(mirror,[0,2,4],.1)
        np.testing.assert_allclose(x['coef'],y['coef'],atol=1e-8)

    def test_same_day_state_is_rejected(self):
        s=a.State();s.obs.append({'d':date(2024,1,10)})
        with self.assertRaises(AssertionError):s.prior(date(2024,1,10),'L')

    def test_unknown_history_is_explicit_and_not_injury(self):
        x,_,_=a.State().prior(date(2024,1,10),None)
        self.assertEqual(x[5],0);self.assertEqual(x[6],0);self.assertEqual(x[7],1);self.assertEqual(x[9],1)

    def test_unknown_hand_does_not_create_a_matchup_record(self):
        s=a.State();s.last=date(2024,1,1);s.obs.append({'d':s.last,'res':.3,'sets':3,'hand':None,'retired':False,'stats':np.zeros(5)})
        x,_,_=s.prior(date(2024,1,3),None);self.assertEqual(x[8],0)

    def test_long_break_is_labelled_layoff_not_retirement(self):
        s=a.State();s.last=date(2023,12,1)
        x,_,_=s.prior(date(2024,2,1),'R');self.assertEqual(x[5],1);self.assertEqual(x[6],0)

    def test_target_and_future_results_do_not_change_features(self):
        root=Path(a.__file__).resolve().parent.parent
        if not (root/'scripts/_lib').exists():root=Path('D:/IlMargine/il-margine')
        target={'date':date(2024,1,10),'ids':['1','2'],'raw':{'surface':'Hard','tournament':'Test'}}
        prior={'date':date(2024,1,2),'w':'1','l':'2','tour':'9','name':'Test','retired':False,'sets':2,'sf':'1','stat':[[50,35,5],[50,30,2]]}
        same=dict(prior,date=target['date']);future=dict(prior,date=date(2024,1,12),w='2',l='1')
        x=[copy.deepcopy(target)];y=[copy.deepcopy(target)]
        a.build_features(x,[prior,same],{'1':'R','2':'L'},root)
        a.build_features(y,[prior,dict(same,w='2',l='1'),future],{'1':'R','2':'L'},root)
        np.testing.assert_array_equal(x[0]['x'],y[0]['x']);self.assertLess(x[0]['last_input'],str(target['date']))

    def test_form_uses_residual_not_unadjusted_wins(self):
        # A favourite's expected win contributes no residual form advantage.
        s=a.State();s.last=date(2024,1,1);s.obs.append({'d':s.last,'res':0.,'sets':2,'hand':'R','retired':False,'stats':np.zeros(5)})
        x,_,_=s.prior(date(2024,1,5),'R');self.assertEqual(x[0],0);self.assertEqual(x[1],0);self.assertEqual(x[8],0)

    def test_scheduled_venue_is_available_without_future_match_statistics(self):
        root=Path(a.__file__).resolve().parent.parent
        if not (root/'scripts/_lib').exists():root=Path('D:/IlMargine/il-margine')
        target={'date':date(2026,1,5),'fixture_date':date(2026,1,8),'ids':['1','2'],'raw':{'surface':'Hard','tournament':'Test'}}
        prior={'date':date(2025,1,2),'w':'1','l':'2','tour':'9','name':'Test','retired':False,'sets':2,'sf':'1','stat':[[50,35,5],[50,30,2]]}
        future=dict(prior,date=target['fixture_date'])
        x=[copy.deepcopy(target)];y=[copy.deepcopy(target)]
        a.build_features(x,[prior,future],{'1':'R','2':'L'},root)
        a.build_features(y,[prior,dict(future,stat=[[999,999,999],[999,0,0]])],{'1':'R','2':'L'},root)
        np.testing.assert_array_equal(x[0]['x'],y[0]['x'])
        self.assertNotEqual(x[0]['x'][12],0)
        self.assertEqual(x[0]['last_input'],'2025-01-02')

if __name__=='__main__':unittest.main()
