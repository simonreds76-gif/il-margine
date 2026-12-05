import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import requests

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


planner = load('goalscorer_planner_test', 'goalscorer-live-schedule.py')
hosted = load('goalscorer_hosted_test', 'goalscorer-live-hosted.py')


class CalendarTests(unittest.TestCase):
    def error(self, code):
        response = requests.Response()
        response.status_code = code
        return requests.HTTPError('private provider details', response=response)

    def test_temporary_failure_recovers_without_rerunning_the_slate(self):
        response = Mock()
        response.json.return_value = {'leagues': []}
        with patch.object(requests,'get',side_effect=[self.error(503),requests.Timeout(),response]) as reads, patch.object(planner.time,'sleep') as sleep:
            self.assertEqual(planner.fetch_daily_payload('20261130'), {'leagues': []})
        self.assertEqual([c.kwargs['params']['date'] for c in reads.call_args_list], ['20261130']*3)
        self.assertEqual([c.args for c in sleep.call_args_list], [(2,), (4,)])

    def test_exhaustion_reports_day_status_and_attempt(self):
        with patch.object(requests,'get',side_effect=self.error(502)) as reads, patch.object(planner.time,'sleep'):
            with self.assertRaisesRegex(planner.CalendarUnavailable,r'20261130 failed \(502, attempt 3\)'):
                planner.fetch_daily_payload('20261130')
        self.assertEqual(reads.call_count,3)

    def test_access_failure_or_rate_limit_stops_on_first_attempt(self):
        for code in (401,403,429):
            with self.subTest(code=code), patch.object(requests,'get',side_effect=self.error(code)) as reads, patch.object(planner.time,'sleep') as sleep:
                with self.assertRaisesRegex(planner.CalendarUnavailable,f'{code}, attempt 1'):
                    planner.fetch_daily_payload('20261130')
                reads.assert_called_once()
                sleep.assert_not_called()

    def test_bad_response_cannot_look_like_an_empty_calendar(self):
        for body in (None,{}, {'leagues':'unavailable'}):
            response = Mock()
            response.json.return_value = body
            with self.subTest(body=body), patch.object(requests,'get',return_value=response):
                with self.assertRaisesRegex(planner.CalendarUnavailable,'invalid_payload'):
                    planner.fetch_daily_payload('20261130')

    def test_hosted_schedule_surfaces_reason_and_saves_failure_before_exit(self):
        error='calendar 20261130 failed (503, attempt 3)'
        proc=subprocess.CompletedProcess([],1,'','unrelated private text\n'+error)
        stderr=io.StringIO()
        with patch.object(hosted,'run_cmd',return_value=proc) as child, patch.object(hosted,'read_json',return_value=None), patch.object(hosted,'write_status') as save, contextlib.redirect_stderr(stderr):
            self.assertEqual(hosted.main(),1)
        self.assertIn(error,stderr.getvalue())
        self.assertNotIn('private text',stderr.getvalue())
        self.assertEqual(save.call_args.kwargs['state'],'failed')
        self.assertEqual(save.call_args.kwargs['message'],stderr.getvalue().strip())
        child.assert_called_once()

    def test_child_traceback_only_exposes_exception_type(self):
        proc=subprocess.CompletedProcess([],1,'','ValueError: private input details')
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hosted.child_failure('Lineup',proc),'Lineup failed (exit 1): ValueError')

    def test_a_failed_pipeline_step_names_its_script_and_the_underlying_error_class(self):
        step="subprocess.CalledProcessError: Command '['/usr/bin/python', '/home/runner/work/x/scripts/goalscorer-fetch-lineups.py', '--league', 'epl']' returned non-zero exit status 1."
        proc=subprocess.CompletedProcess([],1,'',"requests.exceptions.ReadTimeout: HTTPSConnectionPool(host='private.example')\nTraceback (most recent call last):\n"+step)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hosted.child_failure('Lineup',proc),'Lineup failed (exit 1): ReadTimeout in goalscorer-fetch-lineups.py')
        proc=subprocess.CompletedProcess([],1,'','a private message with no error class\n'+step)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hosted.child_failure('Lineup',proc),'Lineup failed (exit 1): goalscorer-fetch-lineups.py stopped without an error class')

    def test_a_feed_hold_is_reported_with_its_own_fixed_reason(self):
        step="subprocess.CalledProcessError: Command '['/usr/bin/python', '/home/runner/work/x/scripts/fotmob-fetch-lineups.py', '--league-id', '87']' returned non-zero exit status 1."
        proc=subprocess.CompletedProcess([],1,'',"soccer_data_feed.Pending: Daily free allowance reserved; retained for next UTC day\nTraceback (most recent call last):\n"+step)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hosted.child_failure('Lineup',proc),
                             'Lineup failed (exit 1): Pending (Daily free allowance reserved; retained for next UTC day) in fotmob-fetch-lineups.py')
        proc=subprocess.CompletedProcess([],1,'',"soccer_data_feed.Pending: https://private.example/path?key=abc\n"+step)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hosted.child_failure('Lineup',proc),'Lineup failed (exit 1): Pending in fotmob-fetch-lineups.py')
