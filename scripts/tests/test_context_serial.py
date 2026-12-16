import importlib.util,subprocess,unittest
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
if __name__=='__main__':unittest.main()
