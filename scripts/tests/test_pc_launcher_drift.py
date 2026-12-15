import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import tennis_refresh_freshness as freshness


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class PCLauncherDriftTests(unittest.TestCase):
    def test_totals_report_names_custom_source(self):
        totals = load('backtest-tennis-props-totals')
        source = totals.ROOT / 'test-input' / 'totals.csv'
        rows = [SimpleNamespace(year=2026, tour='ATP')]
        self.assertEqual(Path(totals.build_gate(rows, source)['source']), Path('test-input/totals.csv'))
        self.assertEqual(Path(totals.build_gate(rows)['source']), totals.DEFAULT_SOURCE.relative_to(totals.ROOT))

    def test_extraction_records_failure_without_certifying(self):
        runner = load('oncourt-extract-all')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / 'scripts'
            scripts.mkdir()
            py = root / 'python.exe'
            py.touch()
            (scripts / 'oncourt-extract-rest.py').touch()
            with patch.object(runner, 'SCRIPTS', scripts), patch.object(runner, 'PY', str(py)), patch.object(runner, '_run_extract_step', return_value=124), patch.object(freshness, 'begin_extraction', return_value={'run_id': 'test'}), patch.object(freshness, 'finish_extraction') as finish, patch.object(freshness, 'atomic') as write:
                self.assertEqual(runner.main(), 124)
                finish.assert_not_called()
                write.assert_called_once_with(root / 'data' / 'oncourt' / 'extraction-status.json', {'run_id': 'test', 'state': 'FAILED', 'stage': 'oncourt-extract-rest', 'exit_code': 124})
