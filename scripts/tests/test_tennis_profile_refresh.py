import importlib.util
import sys
import unittest
import tempfile
import json
import io
import contextlib
import types
import subprocess
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

S=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(S))
import tennis_profile_refresh as m

class FakeStore:
    def __init__(self,rows=(),broken=False):
        self.rows=list(rows);self.calls=[];self.broken=broken
    def read(self,table,cols):
        return [{k:r.get(k) for k in cols} for r in self.rows]
    def write(self,table,rows):
        self.calls.append((table,rows))
        if not self.broken:
            d={m.row_key(r):r for r in self.rows}
            for r in rows:d[m.row_key(r)]={**d.get(m.row_key(r),{}),**r}
            self.rows=list(d.values())

def profile(pid=1,rate=.6):
    return dict(player_id=pid,surface='I.hard',hold_pct=rate,return_pct=.4,match_count=4,
                service_pts=230,return_pts=230,hold_pct_long=rate,return_pct_long=.4,match_count_long=12)

class ProfileRefreshTests(unittest.TestCase):
    def coverage(self):
        games=[dict(winner_id=1,loser_id=2,tour_id=10,round_id=r,date=d,result='6-3 6-3')
               for r,d in [(1,'2026-11-12'),(2,'2026-11-13'),(3,'2026-11-15')]]
        stats=games[:1]
        window={m.fixture_key(r):(date.fromisoformat(r['date']),'I.hard',.72) for r in games[:2]}
        today=[dict(player1_id=1,player2_id=3,tour_id=10,round_id=4,result='')]
        names=[dict(id=i,name=f'Player {i}') for i in (1,2,3)]
        return m.build_coverage(games,stats,window,[profile()],today,names,{10:'I.hard'},date(2026,11,15))

    def test_qualifying_included_and_missing_stats_not_zero(self):
        c=self.coverage();counts=c['current_edition_player_round_counts']
        self.assertEqual(counts,{'INCLUDED':1,'MISSING_OR_INVALID_STATS':1,'SAME_DAY_OR_LATER_EXCLUDED':1})
        self.assertEqual(c['current_edition_player_rounds'][0]['round_id'],1)

    def test_same_day_not_leaked(self):
        self.assertEqual([r['date'] for r in self.coverage()['recent_14_day_included_player_rounds']],['2026-11-12'])

    def test_latest_is_person_specific(self):
        c=self.coverage()['profile_latest_valid_stat_date']
        self.assertEqual(c[0]['latest'],'2026-11-12');self.assertIsNone(c[1]['latest'])

    def test_exact_edition_not_name_join(self):
        g=dict(winner_id=1,loser_id=2,tour_id=11,round_id=1,date='2026-11-12')
        c=m.build_coverage([g],[g],{m.fixture_key(g):(date(2026,11,12),'Hard',1)},
            [profile()],[dict(player1_id=1,player2_id=3,tour_id=10,round_id=4,result='')],[],{10:'I.hard'},date(2026,11,15))
        self.assertEqual(c['current_edition_player_rounds'],[])

    def test_repeat_readback_writes_nothing(self):
        store=FakeStore([profile()]);result=m.verify_rows([profile()],store,True)
        self.assertEqual(store.calls,[])
        self.assertTrue(all(t['verified'] for t in result.values()))

    def test_only_changed_rows_written(self):
        store=FakeStore([profile(),profile(2)])
        result=m.verify_rows([profile(),profile(2,.7)],store,True)
        self.assertEqual(result['player_surface_stats_v2']['written'],1)
        self.assertEqual(store.calls[0][1],[profile(2,.7)])

    def test_failed_readback_not_certified(self):
        with self.assertRaisesRegex(ValueError,'profile_readback_mismatch'):
            m.verify_rows([profile()],FakeStore(broken=True),True)

    def test_audit_cannot_write(self):
        store=FakeStore();r=m.verify_rows([profile()],store,False)
        self.assertEqual(store.calls,[]);self.assertNotIn('verified',r['player_surface_stats_v2'])

    def test_forbidden_table(self):
        with self.assertRaisesRegex(ValueError,'not_allowed'):
            m.Store.request(object(),'POST','daily_fair_odds')

    def test_null_and_exact_zero_are_different(self):
        self.assertEqual(m.changed_rows([profile(rate=0)],[profile(rate=None)]),[profile(rate=0)])

    def test_daily_refresh_precedes_context_and_prices(self):
        s=(S/'run-daily-odds.py').read_text(encoding='utf-8')
        self.assertLess(s.index('str(ROOT / "scripts" / "tennis_profile_refresh.py")'),s.index('str(ROOT / "scripts" / "refresh-tennis-context-serial.py")'))

    def test_direct_pricing_guard(self):
        s=(S/'run-fair-odds-refresh.py').read_text(encoding='utf-8')
        self.assertLess(s.index('profiles = ensure_profiles(ROOT)'),s.index('try:result=subprocess.run'))

    def test_early_build_failure_invalidates_previous_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'receipt.json'
            path.write_text(json.dumps({'state':'VERIFIED','profile_digest':'old'}))
            with patch.object(m,'_ensure_profiles',side_effect=ValueError('bad source')):
                with self.assertRaises(ValueError):m.ensure_profiles(Path(tmp),receipt_path=path)
            result=json.loads(path.read_text())
            self.assertEqual(result['state'],'FAILED')
            self.assertEqual(result['last_verified']['profile_digest'],'old')

    def test_failed_readonly_audit_preserves_previous_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'receipt.json';path.write_text('{"state":"VERIFIED"}')
            with patch.object(m,'_ensure_profiles',side_effect=ValueError('bad source')):
                with self.assertRaises(ValueError):m.ensure_profiles(Path(tmp),audit_only=True,receipt_path=path)
            self.assertEqual(json.loads(path.read_text())['state'],'VERIFIED')

    def wrapper(self):
        spec=importlib.util.spec_from_file_location('profile_guard_wrapper',S/'run-fair-odds-refresh.py')
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

    def test_failed_profile_readback_stops_engine(self):
        mod=self.wrapper()
        with tempfile.TemporaryDirectory() as tmp, patch.object(mod,'ROOT',Path(tmp)), \
             patch.object(sys,'argv',['refresh']), \
             patch('tennis_refresh_freshness.verified_pricing_inputs',return_value={'source':'ok'}), \
             patch.object(m,'ensure_profiles',side_effect=ValueError('profile_readback_mismatch')), \
             patch.object(mod.subprocess,'run') as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mod.main(),1);run.assert_not_called()
            receipt=json.loads((Path(tmp)/'data/tennis-input-health/forecast-freshness.json').read_text())
            self.assertEqual(receipt['state'],'INPUTS_UNVERIFIED')

    def test_successful_forecast_receipt_pins_profile_generation(self):
        mod=self.wrapper();profiles=dict(input_signature='input',profile_digest='rows',as_of='2026-11-15',profile_count=100)
        result=types.SimpleNamespace(returncode=0,stdout='Computed 2 fair odds rows\nSynced daily_fair_odds: 2 current\n',stderr='')
        with tempfile.TemporaryDirectory() as tmp, patch.object(mod,'ROOT',Path(tmp)), \
             patch.object(sys,'argv',['refresh']), \
             patch('tennis_refresh_freshness.verified_pricing_inputs',return_value={'source':'ok'}), \
             patch.object(m,'ensure_profiles',return_value=profiles), \
             patch.object(mod.subprocess,'run',return_value=result), \
             patch.object(mod.runpy,'run_path',return_value={'SUPABASE_URL':'https://example.invalid','_headers':lambda:{}}), \
             patch.object(mod,'stamp_current'), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mod.main(),0)
            receipt=json.loads((Path(tmp)/'data/tennis-input-health/forecast-freshness.json').read_text())
            self.assertEqual(receipt['state'],'VERIFIED');self.assertEqual(receipt['player_profiles'],profiles)

    def test_blank_player_name_does_not_block_other_profiles(self):
        g=dict(winner_id=1,loser_id=2,tour_id=10,round_id=1,date='2026-11-12')
        c=m.build_coverage([g],[g],{m.fixture_key(g):(date(2026,11,12),'I.hard',.72)},
            [profile()],[dict(player1_id=1,player2_id=3,tour_id=10,round_id=4,result='')],
            [dict(id=1,name=None)],{10:'I.hard'},date(2026,11,15))
        self.assertEqual(c['current_edition_player_round_counts'],{'INCLUDED':1})

    def test_interruption_cannot_leave_old_green_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'receipt.json';path.write_text('{"state":"VERIFIED","profile_digest":"old"}')
            def killed(*args,**kw):
                self.assertEqual(json.loads(path.read_text())['state'],'IN_PROGRESS')
                raise KeyboardInterrupt()
            with patch.object(m,'_ensure_profiles',side_effect=killed):
                with self.assertRaises(KeyboardInterrupt):m.ensure_profiles(Path(tmp),receipt_path=path)
            self.assertEqual(json.loads(path.read_text())['state'],'IN_PROGRESS')

    def test_two_failures_preserve_actual_last_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'receipt.json';path.write_text('{"state":"VERIFIED","checked_at":"original"}')
            with patch.object(m,'_ensure_profiles',side_effect=ValueError('bad_source')):
                for _ in range(2):
                    with self.assertRaises(ValueError):m.ensure_profiles(Path(tmp),receipt_path=path)
            self.assertEqual(json.loads(path.read_text())['last_verified']['checked_at'],'original')

    def test_coverage_error_keeps_valid_builder_rows(self):
        spec=importlib.util.spec_from_file_location('coverage_test_builder',S/'oncourt-compute-player-stats-extended.py')
        b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
        g=dict(winner_id='1',loser_id='2',tour_id='10',round_id='1',date=(date.today()-timedelta(days=1)).isoformat())
        stat=dict(g)
        for p in ('w_','l_'):
            for k,v in dict(fsof=60,svpt=60,fs=40,w1s=30,w2s=10,w2sof=20,rpw=20,rpwof=60).items():stat[p+k]=str(v)
        tables={'games_atp.csv':[g],'stat_atp.csv':[stat],
            'tours_atp.csv':[dict(id='10',court_id='3',rank='1',name='Test Challenger')],
            'courts.csv':[dict(id='3',name='I.hard')],'players_atp.csv':[],'today_atp.csv':[]}
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'out.json'
            for name in tables:(Path(tmp)/name).touch()
            with patch.object(b,'DATA_DIR',tmp),patch.object(b,'load_csv',side_effect=lambda p:tables[Path(p).name]), \
                 patch.object(m,'build_coverage',side_effect=TypeError('broken diagnostic')), \
                 patch.object(sys,'argv',['builder','--dry-run','--output-json',str(output)]),contextlib.redirect_stdout(io.StringIO()):b.main()
            payload=json.loads(output.read_text());self.assertEqual(len(payload['rows']),2)
            self.assertEqual(payload['coverage']['state'],'COVERAGE_UNAVAILABLE')

    def test_non_object_cache_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'cache.json';p.write_text('[1,2]')
            self.assertEqual(m.load(p),{})

    def test_builder_timeout_is_sanitized_and_recorded(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(m.os.environ,{'ILMARGINE_SCRATCH':tmp}), \
             patch.object(m,'source_signature',return_value=({},'test')), \
             patch.object(m.subprocess,'run',side_effect=subprocess.TimeoutExpired(['builder'],120)):
            path=Path(tmp)/'receipt.json'
            with self.assertRaisesRegex(RuntimeError,'profile_build_timeout'):
                m.ensure_profiles(Path(tmp),receipt_path=path)
            self.assertEqual(m.load(path)['reason'],'profile_build_timeout')

    def test_cache_digest_mismatch_forces_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(m.os.environ,{'ILMARGINE_SCRATCH':tmp}), \
             patch.object(m,'source_signature',return_value=({},'test')), \
             patch.object(m.subprocess,'run',side_effect=subprocess.TimeoutExpired(['builder'],120)) as build:
            path=Path(tmp)/'data/tennis-input-health/profile-build-cache.json';path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'input_signature':'test','rows':[profile()],'profile_digest':'tampered'}))
            with self.assertRaisesRegex(RuntimeError,'profile_build_timeout'):m.ensure_profiles(Path(tmp))
            build.assert_called_once()

    def test_builder_gets_enough_time(self):
        # 17 Dec 2026: the build took ~125 s after a restart and hit a 120 s cap.
        with tempfile.TemporaryDirectory() as tmp,patch.dict(m.os.environ,{'ILMARGINE_SCRATCH':tmp}), \
             patch.object(m,'source_signature',return_value=({},'test')), \
             patch.object(m.subprocess,'run',side_effect=subprocess.TimeoutExpired(['builder'],1)) as build:
            m.os.environ.pop('TENNIS_PROFILE_BUILD_TIMEOUT_SECONDS',None)
            with self.assertRaisesRegex(RuntimeError,'profile_build_timeout'):m.ensure_profiles(Path(tmp))
            self.assertEqual(build.call_args.kwargs['timeout'],300)

    def test_builder_timeout_can_be_set_and_bad_values_fall_back(self):
        self.assertEqual(m.build_timeout_seconds({'TENNIS_PROFILE_BUILD_TIMEOUT_SECONDS':'450'}),450)
        for bad in ('', 'x', '0', '-5'):
            self.assertEqual(m.build_timeout_seconds({'TENNIS_PROFILE_BUILD_TIMEOUT_SECONDS':bad}),300)

    def test_daily_odds_step_outlasts_the_builder(self):
        src=(S/'run-daily-odds.py').read_text(encoding='utf-8')
        i=src.index('label="Daily player profiles: exact inputs, changed rows and readback"')
        block=src[i:i+200]
        outer=int(block.split('timeout_seconds=')[1].split(')')[0].split(',')[0])
        self.assertGreaterEqual(outer,m.build_timeout_seconds({})+120)

    def test_whole_odds_step_has_room_for_the_longer_profile_step(self):
        # The odds step usually takes 9-16 min; the profile step may now take 3 min longer.
        for name in ('oncourt-am-refresh.ps1','oncourt-daily.ps1'):
            src=(S/name).read_text(encoding='utf-8-sig')
            self.assertIn('$dailyOddsTimeoutSeconds = 1500',src,name)

    def test_date_change_invalidates_signature(self):
        with patch.object(m,'file_hash',return_value='same'):
            a=m.source_signature(Path('/not-read'),date(2026,11,15))[1]
            b=m.source_signature(Path('/not-read'),date(2026,11,16))[1]
        self.assertNotEqual(a,b)

if __name__=='__main__':unittest.main()
