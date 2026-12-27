import ast,importlib.util,subprocess,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('serial',Path(__file__).parents[1]/'refresh-tennis-context-serial.py');M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
class SerialTests(unittest.TestCase):
 def test_busy_owner_retried_then_exact_builder_succeeds(self):
  busy=subprocess.CompletedProcess([],1,M.BUSY+'\n','');ok=subprocess.CompletedProcess([],0,'READY\n','')
  with patch.object(M.subprocess,'run',side_effect=[busy,ok]) as run,patch.object(M.time,'sleep'):
   self.assertEqual(M.refresh(Path('repo')),0);self.assertEqual(run.call_count,2)
   self.assertIn('tennis_pricing_context.py',str(run.call_args.args[0][1]))
 def test_real_data_error_not_retried_or_suppressed(self):
  with patch.object(M.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'Source changed during rebuild','')) as run:
   self.assertEqual(M.refresh(Path('repo')),1);self.assertEqual(run.call_count,1)
 def test_busy_timeout_preserves_failure(self):
  with patch.object(M.subprocess,'run',return_value=subprocess.CompletedProcess([],1,M.BUSY,'')):
   self.assertEqual(M.refresh(Path('repo'),lock_wait=0),1)
 def test_builder_timeout_is_failure(self):
  with patch.object(M.subprocess,'run',side_effect=subprocess.TimeoutExpired('builder',1)):
   self.assertEqual(M.refresh(Path('repo')),124)
class BudgetTests(unittest.TestCase):
 # 26 Dec 2026: the PC was slow, the build needed more than 200 s and the whole 22:30 run stopped.
 def test_budget_can_be_set_and_reaches_the_builder(self):
  with patch.object(M.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'READY\n','')) as run:
   self.assertEqual(M.main(['--root','repo','--budget','600']),0)
   self.assertGreater(run.call_args.kwargs['timeout'],590);self.assertLessEqual(run.call_args.kwargs['timeout'],600)
 def test_default_budget_is_unchanged_for_other_callers(self):
  with patch.object(M.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'READY\n','')) as run:
   self.assertEqual(M.main(['--root','repo']),0)
   self.assertGreater(run.call_args.kwargs['timeout'],220);self.assertLessEqual(run.call_args.kwargs['timeout'],230)
 def test_daily_run_gives_the_step_ten_minutes_and_stays_fatal(self):
  tree=ast.parse((Path(__file__).parents[1]/'run-daily-odds.py').read_text(encoding='utf-8'))
  calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and getattr(n.func,'id','')=='run_cmd'
         and 'refresh-tennis-context-serial.py' in ast.unparse(n.args[0])]
  self.assertEqual(len(calls),1)
  command=[e.value for e in calls[0].args[0].elts if isinstance(e,ast.Constant)]
  budget=int(command[command.index('--budget')+1])
  keys={k.arg:ast.literal_eval(k.value) for k in calls[0].keywords if k.arg in('fatal','timeout_seconds')}
  self.assertEqual(budget,600);self.assertTrue(keys['fatal'])
  # The inner limit must end first, so the builder is stopped cleanly and says why.
  self.assertGreater(keys['timeout_seconds'],budget)

if __name__=='__main__':unittest.main()
