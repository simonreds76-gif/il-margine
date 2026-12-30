import json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).parent/'staged'),'D:/IlMargine/il-margine/scripts']
import tennis_runtime_health as H
from tennis_step_scope import DIAGNOSTIC_RECOVERY
import tennis_input_health as I

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.now=datetime(2026,11,16,12,tzinfo=timezone.utc)
        p=patch('tennis_host_interruption.boot_time',return_value=None);p.start();self.addCleanup(p.stop)
        self.script,self.label=next(iter(DIAGNOSTIC_RECOVERY))
        self.required=DIAGNOSTIC_RECOVERY[(self.script,self.label)][1][1]
        self.old=self.step(self.script,self.label,self.now-timedelta(days=2),1,'bookmaker-identity-test')
        self.oldpath=self.root/H.REL/(self.old['step_id']+'.json');self.before=self.oldpath.read_bytes()
    def step(self,script,label,when,code=0,run='scheduled'):
        t=H.begin(self.root,label,script,600,now=when,run_id=run)
        H.finish(self.root,t,code,now=when+timedelta(seconds=1));return t
    def recover(self,**kw):
        return [self.step(s,l,kw.get('when',self.now-timedelta(hours=1)),kw.get('code',0),kw.get('run','scheduled')) for s,l in self.required]
    def summary(self):return H.summary(self.root,now=self.now)
    def test_all_verified_replacements_archive_without_rewriting_failure(self):
        self.recover();s=self.summary()
        self.assertEqual(s['issues'],[])
        self.assertEqual(s['archived_steps'][0]['lifecycle'],'RECOVERED_DIAGNOSTIC')
        self.assertEqual(len(s['archived_steps'][0]['recovery_evidence']),len(self.required))
        self.assertEqual(self.oldpath.read_bytes(),self.before)
    def test_partial_recovery_does_not_clear(self):
        self.step(*self.required[0],self.now-timedelta(hours=1))
        self.assertIn(self.label,[r['label'] for r in self.summary()['issues']])
    def test_pre_failure_or_future_success_does_not_clear(self):
        for when in (self.now-timedelta(days=3),self.now+timedelta(hours=1)):
            self.recover(when=when)
            self.assertIn(self.label,[r['label'] for r in self.summary()['issues']])
    def test_mixed_runs_do_not_clear(self):
        self.recover();self.step(*self.required[0],self.now-timedelta(minutes=20),run='different')
        self.assertIn(self.label,[r['label'] for r in self.summary()['issues']])
    def test_current_real_failure_remains_visible(self):
        self.recover();self.step(*self.required[0],self.now-timedelta(minutes=20),code=1)
        self.assertIn(self.required[0][1],[r['label'] for r in self.summary()['issues']])
    def test_unknown_failure_never_expires(self):
        self.recover();self.step('prices.py','Unknown old failure',self.now-timedelta(days=60),1)
        self.assertEqual([r['label'] for r in self.summary()['issues']],['Unknown old failure'])
    def test_scheduled_failure_not_treated_as_diagnostic(self):
        self.step(self.script,self.label,self.now-timedelta(days=2),1,'scheduled-real')
        self.recover();self.assertIn(self.label,[r['label'] for r in self.summary()['issues']])
    def test_corrupt_replacement_stays_visible(self):
        tokens=self.recover();(self.root/H.REL/(tokens[0]['step_id']+'.json')).write_text('broken')
        self.assertIn(self.label,[r['label'] for r in self.summary()['issues']])
    def test_unresolved_failure_cannot_act_as_recovery(self):
        tokens=self.recover();p=self.root/H.REL/(tokens[0]['step_id']+'.json');r=H.read(p)
        r['unresolved_failure']={'status':'FAILED'};H.atomic(p,r)
        self.assertIn(self.label,[r['label'] for r in self.summary()['issues']])
    def test_running_repair_not_hidden_by_replacement(self):
        self.recover();H.begin(self.root,self.label,self.script,600,now=self.now,run_id='bookmaker-identity-retry')
        self.assertEqual(self.summary()['archived_steps'],[])

if __name__=='__main__':unittest.main()
