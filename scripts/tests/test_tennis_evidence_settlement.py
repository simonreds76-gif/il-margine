import importlib.util
from pathlib import Path
import unittest
SPEC=importlib.util.spec_from_file_location('evidence_settlement',Path(__file__).resolve().parents[1]/'tennis-settle-model-evidence.py')
module=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(module)

class EvidenceSettlementTests(unittest.TestCase):
    def test_duplicate_and_quarantine_exclusions_survive_recheck(self):
        for row in ({'settlement_note':'duplicate_contract_of:123'}, {'settlement_note':'duplicate_reprice_of:123'},
                    {'settlement_note':'duplicate_reschedule_of:123'}, {'settlement_note':'void_replaced_match:withdrawal'},
                    {'duplicate_of_signal_id':'123'}, {'settlement_status':'quarantined'}, {'quarantine_reason':'late quote'}):
            self.assertTrue(module.protected_row(row),row)
        self.assertFalse(module.protected_row({'settlement_status':'void','settlement_note':'void_score:6-4 1-0 ret.'}))

    def test_cancellation_needs_pair_date_and_source(self):
        item={'players':['A','B'],'from':'2026-08-20','to':'2026-08-24','outcome':'VOID','source_url':'https://example.org/result'}
        row={'player':'B','opponent':'A','date':'2026-08-23'}
        self.assertEqual(module.cancellation(row,[item],str.lower),item)
        self.assertIsNone(module.cancellation({**row,'date':'2026-07-23'},[item],str.lower))
        self.assertIsNone(module.cancellation({**row,'opponent':'C'},[item],str.lower))
        self.assertIsNone(module.cancellation(row,[{**item,'source_url':''}],str.lower))

class LifecycleTests(unittest.TestCase):
    def test_retired_capture_survives_settlement_without_changing_results(self):
        report={'status':'SHADOW_ONLY','markets':{'aces':{'roi_pct':-78.75}},'config_hash':'frozen'}
        result=module.apply_capture_lifecycle(report,'full-refresh-v1',{'capture_enabled':False})
        self.assertEqual(result['status'],'SOURCE_UPGRADE_APPLIED_SETTLING')
        self.assertEqual(result['markets'],{'aces':{'roi_pct':-78.75}})
        self.assertEqual(result['config_hash'],'frozen')
        self.assertFalse(result['capture_enabled'])

    def test_registration_block_is_not_hidden(self):
        result=module.apply_capture_lifecycle({'status':'BLOCKED','error':'hash mismatch'},'full-refresh-v1',{'capture_enabled':False})
        self.assertEqual(result['status'],'BLOCKED')
        self.assertEqual(result['error'],'hash mismatch')

    def test_other_experiments_and_missing_config_are_not_retired(self):
        for name,config in [('rate-trend-v1',{'capture_enabled':False}),('full-refresh-v1',{}),('full-refresh-v1',{'capture_enabled':True})]:
            self.assertEqual(module.apply_capture_lifecycle({'status':'SHADOW_ONLY'},name,config),{'status':'SHADOW_ONLY'})

if __name__=='__main__':unittest.main()
