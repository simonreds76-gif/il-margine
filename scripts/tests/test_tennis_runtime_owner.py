import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tennis_runtime_health as R


class OwnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop('TENNIS_RUNTIME_PARENT_TOKEN', None)

    def start(self):
        return R.begin(self.root, 'Current projection', 'board.py', 300)

    def test_real_owner_is_alive(self):
        token = self.start()
        self.assertEqual(token['owner_pid'], os.getpid())
        self.assertEqual(R.summary(self.root)['issues'], [])

    def test_dead_owner_visible_before_deadline(self):
        self.start()
        with patch.object(R, 'process_birth', return_value=None):
            self.assertEqual(R.summary(self.root)['issues'][0]['issue'], 'PROCESS_INTERRUPTED')

    def test_recycled_pid_is_not_original_owner(self):
        self.start()
        with patch.object(R, 'process_birth', return_value='different creation time'):
            self.assertEqual(R.summary(self.root)['issues'][0]['issue'], 'PROCESS_INTERRUPTED')

    def test_access_denied_does_not_report_interruption(self):
        self.start()
        with patch.object(R, 'process_birth', side_effect=PermissionError):
            self.assertEqual(R.summary(self.root)['issues'], [])

    def test_foreign_host_snapshot_does_not_inspect_local_pid(self):
        token = self.start()
        token['owner_host'] = 'another-host'
        R.atomic(self.root / R.REL / (token['step_id']+'.json'), token)
        with patch.object(R, 'process_birth', side_effect=AssertionError('Foreign PID')):
            self.assertEqual(R.summary(self.root)['issues'], [])

    def test_completed_receipt_not_invalidated_when_owner_exits(self):
        token = self.start()
        R.finish(self.root, token, 0)
        with patch.object(R, 'process_birth', return_value=None):
            self.assertEqual(R.summary(self.root)['state'], 'OK')

    def test_retry_preserves_original_failed_and_unfinished_receipts(self):
        first = self.start()
        second = self.start()
        archive = self.root / R.REL.parent / 'attempts' / (first['step_id'] + '-' + first['attempt_id'] + '.json')
        self.assertEqual(R.read(archive), first)
        failed = R.finish(self.root, second, 124)
        third = self.start()
        archive = archive.with_name(second['step_id'] + '-' + second['attempt_id'] + '.json')
        self.assertEqual(R.read(archive), failed)
        R.finish(self.root, third, 0)
        self.assertEqual(R.summary(self.root)['state'], 'OK')

    def test_cli_records_calling_wrapper_not_short_lived_helper(self):
        result = subprocess.run([sys.executable, '-B', R.__file__, '--root', str(self.root), 'begin',
                                 '--label64', base64.b64encode(b'CLI parent').decode(),
                                 '--script', 'board.py', '--timeout', '60', '--owner-pid', str(os.getpid())], capture_output=True, text=True, check=True)
        token = json.loads(base64.b64decode(result.stdout.strip()))
        self.assertEqual(token['owner_pid'], os.getpid())
        self.assertEqual(R.summary(self.root)['issues'], [])

    def test_real_killed_owner_is_detected_and_exact_retry_clears_it(self):
        code = 'import sys,time;from pathlib import Path;sys.path.insert(0,sys.argv[1]);import tennis_runtime_health as R;R.begin(Path(sys.argv[2]),"Killed wrapper","board.py",60);time.sleep(60)'
        process = subprocess.Popen([sys.executable, '-B', '-c', code, str(Path(R.__file__).parent), str(self.root)])
        try:
            deadline = time.monotonic() + 5
            while not list((self.root / R.REL).glob('*.json')) and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(list((self.root / R.REL).glob('*.json')))
            process.kill()
            process.wait(timeout=5)
            self.assertEqual(R.summary(self.root)['issues'][0]['issue'], 'PROCESS_INTERRUPTED')
            token = R.begin(self.root, 'Killed wrapper', 'board.py', 60)
            R.finish(self.root, token, 0)
            self.assertEqual(R.summary(self.root)['issues'], [])
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
