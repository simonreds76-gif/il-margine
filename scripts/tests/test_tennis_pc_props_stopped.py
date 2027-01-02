"""2 Jan 2027: every PC tennis run ended red on the old props models, which stopped on 30 December.

The PC keeps one props job: reading Grosvenor for the break-point paper study. Bet365's double faults and aces are
read match by match on GitHub, and the double-fault record takes them from there. The old projection board, the price
comparison and their checks no longer run on the PC. Open bets of the old models still settle at night."""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import tennis_input_freshness as freshness
import tennis_runtime_health as runtime
import tennis_step_scope as scope

NOW = datetime(2027, 1, 2, 11, 30, tzinfo=timezone.utc)
STOPPED = (('run-tennis-props-daily.py', 'tennis props hosted-price comparison'),
           ('run-tennis-props-daily.py', 'tennis props aces/DF board'),
           ('ensure-tennis-props-capture.py', 'hosted tennis props freshness recovery'),
           ('tennis_props_empty_scope.py', 'tennis props projection board'),
           ('tennis-daily-signal-digest.py', 'daily tennis Telegram props delta'))


def text(name):
    return (SCRIPTS / name).read_text(encoding='utf-8-sig')


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class PcRuns(unittest.TestCase):
    def test_each_run_only_reads_prices(self):
        for name in ('oncourt-am-refresh.ps1', 'oncourt-daily.ps1'):
            source = text(name)
            self.assertEqual(source.count('run-tennis-props-daily.py'), 1, name)
            self.assertIn('"--capture-only"', source, name)
            for part in ('ensure-tennis-props-capture', 'tennis_props_empty_scope', '--comparison-only', '--skip-odds', '--capture-receipt', 'pipeline-health',
                         'tennisPropsBoardExit', 'tennisPropsCompareExit', 'tennisPropsCoreExit', 'propsDigest', 'propsReceiptPath', 'hostedCaptureExit'):
                self.assertNotIn(part, source, name)

    def test_a_failed_price_read_still_shows(self):
        self.assertIn('TennisPropsCaptureFailed', text('oncourt-am-refresh.ps1'))
        self.assertIn('Set-RunStatusFailure "TennisPropsFailed"', text('oncourt-daily.ps1'))

    def test_open_bets_still_settle_at_night(self):
        self.assertIn('tennis-settle-model-evidence.py', text('oncourt-settle-nightly.ps1'))
        self.assertIn("load('tennis-props-settle-shadow.py')", text('tennis-settle-model-evidence.py'))


class Bet365OnThePc(unittest.TestCase):
    def test_the_pc_makes_no_bet365_call(self):
        scrape = load('pc_props_scrape', 'tennis-props-scrape-bet365.py')
        with patch('moviodds_prices.capture', side_effect=AssertionError('no call from the PC')):
            events, receipt = scrape.bet365_prices(SimpleNamespace(list_only=True, days_ahead=3), [{'id': 1}], NOW)
        self.assertEqual((events, receipt['status'], receipt['errors']), ([], 'READ_ON_GITHUB', []))
        self.assertEqual(receipt['captured_at'], NOW.isoformat())

    def test_github_still_reads_the_matches(self):
        scrape = load('hosted_props_scrape', 'tennis-props-scrape-bet365.py')
        with patch('moviodds_prices.capture', return_value=(['match'], {'status': 'OK'})) as read, patch.object(scrape, 'saved_matches', return_value={'saved'}):
            self.assertEqual(scrape.bet365_prices(SimpleNamespace(list_only=False, days_ahead=2), ['event'], NOW), (['match'], {'status': 'OK'}))
        read.assert_called_once_with('tennis', targets=['event'], days_ahead=2, done={'saved'})


class Health(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_the_price_read_says_the_old_models_are_stopped(self):
        daily = load('pc_props_daily', 'run-tennis-props-daily.py')
        for code in (0, 2):
            with patch.object(daily, 'PROPS_DIR', self.root), patch.object(daily, 'load_env'), patch.object(daily, 'capture_market_prices', return_value=code), \
                    patch.object(sys, 'argv', ['x', '--as-of', '2027-01-02', '--capture-only']):
                self.assertEqual(daily.main(), code)
            saved = json.loads((self.root / 'pipeline-health.json').read_text(encoding='utf-8'))
            self.assertEqual((saved['state'], saved['structural_error'], saved['as_of']), ('STOPPED', False, '2027-01-02'))

    def test_old_failures_of_the_stopped_steps_leave_the_list(self):
        for script, label in STOPPED:
            self.assertEqual(scope.RETIRED_STEPS.get((script, label)), '2027-01-02', label)
            token = runtime.begin(self.root, label, script, 60)
            runtime.finish(self.root, token, 1)
        report = runtime.summary(self.root)
        self.assertEqual(report['issues'], [])
        self.assertEqual(len(report['archived_steps']), len(STOPPED))

    def test_a_failed_price_read_is_not_hidden(self):
        for label in ('tennis props price capture', 'nightly tennis props price capture'):
            token = runtime.begin(self.root, label, 'run-tennis-props-daily.py', 60)
            runtime.finish(self.root, token, 1)
        self.assertEqual(len(runtime.summary(self.root)['issues']), 2)

    def test_nothing_waits_for_files_that_are_no_longer_written(self):
        watchdog = text('tennis-health-check.ps1')
        for part in ('player-props-board.csv', 'pipeline-health.json', 'market-observations-report.txt'):
            self.assertNotIn(part, watchdog)
        ids = {item.id for item in freshness.INPUTS}
        self.assertFalse(ids & {'props_history', 'props_pipeline'})
        self.assertIn('bet365_props', {item.id for item in freshness.HOSTED})      # GitHub's own read stays watched


if __name__ == '__main__':
    unittest.main()
