import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops_morning_failures import check_morning_failure

ENV = {'NEXT_PUBLIC_SUPABASE_URL':'https://db.example', 'SUPABASE_SERVICE_ROLE_KEY':'test-key', 'OPS_ALERT_TELEGRAM_BOT_TOKEN':'test-token', 'OPS_ALERT_TELEGRAM_CHAT_ID':'test-chat'}
ROW = {'run_id':'test-run', 'status':'failed', 'started_at':'2026-09-19T10:05:00Z', 'error_type':'ReturnAtlasRefreshFailed', 'details':{'existing':'kept'}}
class MorningFailureTests(unittest.TestCase):
    def test_daily_odds_failure_notifies_once_and_preserves_the_failed_run(self):
        row = {**ROW, 'error_type': 'DailyOddsFailed'}
        transport = Mock(side_effect=[[row], {'ok': True}, None])
        self.assertTrue(check_morning_failure(ENV, transport))
        calls = transport.call_args_list
        self.assertEqual([call.args[0] for call in calls], ['GET', 'POST', 'PATCH'])
        self.assertIn('Tennis refresh incomplete', calls[1].args[3]['text'])
        self.assertIn(row['run_id'], calls[1].args[3]['text'])
        acknowledged = {**row, **calls[2].args[3]}
        self.assertEqual(acknowledged['status'], 'failed')
        retry = Mock(return_value=[acknowledged])
        self.assertTrue(check_morning_failure(ENV, retry))
        self.assertEqual(retry.call_count, 1)

    def test_auth_failure_requests_publication_recovery_without_claiming_pricing_failed(self):
        transport=Mock(side_effect=[[{**ROW,'error_type':'ReturnAtlasAuthRequired'}],{'ok':True},None])
        self.assertTrue(check_morning_failure(ENV,transport))
        message=transport.call_args_list[1].args[3]['text']
        self.assertIn('Vercel CLI sign-in',message)
        self.assertIn('Retry publication only',message)
        self.assertNotIn('morning pipeline did not complete',message)
    def test_healthy_latest_run_does_not_send(self):
        transport=Mock(return_value=[{**ROW,'status':'ok'}])
        self.assertFalse(check_morning_failure(ENV,transport))
        self.assertEqual(transport.call_count,1)
    def test_running_does_not_send(self):
        transport=Mock(return_value=[{**ROW,'status':'running'}])
        self.assertFalse(check_morning_failure(ENV,transport))
        self.assertEqual(transport.call_count,1)
    def test_failed_run_sends_and_preserves_details(self):
        transport=Mock(side_effect=[[ROW],{'ok':True},None])
        self.assertTrue(check_morning_failure(ENV,transport))
        calls=transport.call_args_list
        self.assertIn('Return Atlas',calls[1].args[3]['text'])
        self.assertEqual(calls[2].args[0],'PATCH')
        self.assertEqual(calls[2].args[3]['details']['existing'],'kept')
        self.assertIn('ops_failure_notified_at',calls[2].args[3]['details'])
    def test_acknowledged_run_is_not_sent_again(self):
        transport=Mock(return_value=[{**ROW,'details':{'ops_failure_notified_at':'already'}}])
        self.assertTrue(check_morning_failure(ENV,transport))
        self.assertEqual(transport.call_count,1)
    def test_telegram_failure_never_acknowledges(self):
        transport=Mock(side_effect=[[ROW],{'ok':False}])
        with self.assertRaises(RuntimeError): check_morning_failure(ENV,transport)
        self.assertEqual(transport.call_count,2)
    def test_missing_telegram_credentials_is_an_error(self):
        transport=Mock(return_value=[ROW])
        with self.assertRaises(RuntimeError): check_morning_failure({**ENV,'OPS_ALERT_TELEGRAM_BOT_TOKEN':''},transport)
        self.assertEqual(transport.call_count,1)
    def test_read_only_unnotified_failure_never_sends_or_acknowledges(self):
        transport=Mock(return_value=[ROW])
        self.assertTrue(check_morning_failure(ENV,transport,read_only=True))
        self.assertEqual(transport.call_count,1)

    def test_failed_acknowledgement_is_still_a_checker_error(self):
        transport=Mock(side_effect=[[ROW],{'ok':True},RuntimeError('ack failed')])
        with self.assertRaises(RuntimeError): check_morning_failure(ENV,transport)
        self.assertEqual(transport.call_count,3)

    def test_missing_morning_record_is_visible_error(self):
        with self.assertRaises(RuntimeError): check_morning_failure(ENV,Mock(return_value=[]))
class VerifiedRecoveryTests(unittest.TestCase):
    def receipt(self):
        return {'run_id': 'test-run', 'method': 'verified_production_deployment',
                'resolved_at': '2026-09-20T12:00:00Z', 'deployment_id': 'dpl_verified',
                'public_url': 'https://ilmargine.bet', 'expected_commit': 'a' * 40,
                'verified_commit': 'a' * 40, 'expected_data_version': 'v1', 'verified_data_version': 'v1'}
    def check(self, receipt, **changes):
        row = {**ROW, 'finished_at': '2026-09-19T11:00:00Z', **changes,
               'details': {'ops_failure_notified_at': 'already', 'ops_failure_resolution': receipt}}
        transport = Mock(return_value=[row])
        result = check_morning_failure(ENV, transport)
        self.assertEqual(transport.call_count, 2 if row['error_type'] == 'TennisPropsRefreshFailed' else 1)
        return result
    def test_verified_recovery_clears_alert_without_writing_or_sending(self):
        self.assertFalse(self.check(self.receipt()))
    def test_auth_recovery_still_requires_verified_receipt(self):
        self.assertFalse(self.check(self.receipt(),error_type='ReturnAtlasAuthRequired'))
        self.assertTrue(self.check({**self.receipt(),'verified_commit':'wrong'},error_type='ReturnAtlasAuthRequired'))
    def test_legacy_generic_failure_requires_exclusive_atlas_diagnosis(self):
        receipt={**self.receipt(),'diagnosed_error_type':'ReturnAtlasAuthRequired',
                 'runtime_failed_scripts':['refresh-return-atlas.py'],'runtime_run_id':'original-runtime-run'}
        self.assertFalse(self.check(receipt,error_type='TennisStepFailed'))
        for extra in [{}, {'runtime_failed_scripts':['pricing.py']},
                      {'runtime_failed_scripts':['refresh-return-atlas.py','pricing.py']},
                      {'runtime_run_id':''}, {'verified_commit':'wrong'}]:
            candidate=self.receipt() if not extra else {**receipt,**extra}
            self.assertTrue(self.check(candidate,error_type='TennisStepFailed'))
    def test_receipt_for_another_run_does_not_clear_failure(self):
        self.assertTrue(self.check({**self.receipt(), 'run_id': 'older-run'}))
    def test_different_error_is_not_cleared(self):
        self.assertTrue(self.check(self.receipt(), error_type='TennisPropsRefreshFailed'))
    def test_unverified_commit_version_or_host_does_not_clear_failure(self):
        for key in ('verified_commit', 'verified_data_version', 'public_url', 'deployment_id', 'method'):
            with self.subTest(key=key):
                self.assertTrue(self.check({**self.receipt(), key: 'wrong'}))
    def test_missing_or_invalid_resolution_time_does_not_clear_failure(self):
        for value in ('', 'wrong', '2026-09-18T12:00:00Z', '2099-01-01T00:00:00Z', '2026-09-20T12:00:00'):
            self.assertTrue(self.check({**self.receipt(), 'resolved_at': value}))

if __name__=='__main__': unittest.main()
