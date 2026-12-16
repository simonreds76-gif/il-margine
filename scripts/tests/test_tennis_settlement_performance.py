import runpy
import unittest
from pathlib import Path
from datetime import date, datetime, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
S = runpy.run_path(str(ROOT/'scripts/tennis-props-settle-shadow.py'))
F = runpy.run_path(str(ROOT/'scripts/tennis-most-aces-forecast.py'))
V = runpy.run_path(str(ROOT/'scripts/tennis-props-aces-over-v4.py'))

class SettlementPerformanceTests(unittest.TestCase):
    def test_date_fast_path_retains_invalid_and_timestamp_handling(self):
        for value, expected in [('2026-10-19T12:00:00Z',date(2026,10,19)),
                                ('2024-02-29',date(2024,2,29)),('2026-02-29',None),('',None),(None,None)]:
            self.assertEqual(S['parse_signal_date'](value),expected)

    def test_unrelated_fixtures_are_not_compared_quadratically(self):
        rows=[dict(tour='ATP',round='R1',tournament='Example',date='2026-10-19',
                   model='model',player1=f'A{i}',player2=f'B{i}',forecast_id=str(i),
                   settlement_status='pending',registered_at_utc='2026-10-18T12:00:00Z') for i in range(200)]
        fn=F['audit_duplicate_forecasts'];original=fn.__globals__['same_fixture']
        with patch.dict(fn.__globals__,same_fixture=__import__('unittest.mock',fromlist=['Mock']).Mock(wraps=original)):
            self.assertEqual(fn(rows),0)
            self.assertEqual(fn.__globals__['same_fixture'].call_count,0)
        duplicate=dict(rows[0],forecast_id='duplicate',date='2026-10-20',registered_at_utc='2026-10-19T12:00:00Z')
        self.assertEqual(fn(rows+[duplicate]),1)
        self.assertEqual(duplicate['canonical_forecast_id'],'0')

    def test_calibration_excludes_wrong_version_and_current_month(self):
        def row(day,version='current',model='frozen'):
            return dict(date=day,history_version=version,model_sha256=model,settlement_status='settled',
                        actual='5',mu_v3='4',mu_mkt='4.5',event_id=day)
        rows=[row('2026-10-10') for _ in range(84)]+[row('2026-09-10','old') for _ in range(241)]
        oct_report=V['calibration_readiness'](rows,datetime(2026,10,19,tzinfo=timezone.utc),history_version='current',model_sha256='frozen')
        self.assertEqual(oct_report['eligible_this_month'],0)
        self.assertEqual(oct_report['available_settled'],84)
        self.assertEqual(oct_report['additional_settled_needed'],116)
        self.assertEqual(oct_report['next_month_boundary'],'2026-11-01')
        nov_report=V['calibration_readiness'](rows,datetime(2026,11,1,tzinfo=timezone.utc),history_version='current',model_sha256='frozen')
        self.assertEqual(nov_report['eligible_this_month'],84)
        self.assertNotEqual(nov_report['state'],'READY_FOR_NEXT_FORECAST')

    def test_readiness_does_not_fit_or_modify_rows(self):
        rows=[dict(date='2026-09-20',history_version='current',model_sha256='frozen',settlement_status='settled',
                   actual='5',mu_v3='4',mu_mkt='4.5',event_id=str(i)) for i in range(200)]
        original=[dict(r) for r in rows]
        fn=V['calibration_readiness']
        with patch.dict(fn.__globals__,fit_parameters=lambda *_:self.fail('Reporting must not fit')):
            report=fn(rows,datetime(2026,10,19,tzinfo=timezone.utc),history_version='current',model_sha256='frozen')
        self.assertEqual(report['state'],'READY_FOR_NEXT_FORECAST')
        self.assertEqual(rows,original)

if __name__=='__main__':unittest.main()
