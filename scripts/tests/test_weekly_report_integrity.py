import importlib.util
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location('weekly',Path(__file__).resolve().parents[1]/'weekly-research-report.py')
w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)
class ReportingRegression(unittest.TestCase):
    def test_new_calibrated_version_retains_results(self):
        payload={'model_review_watchlist':{'schema_version':1,'candidates':[{'id':'shots_market_offset_v1','forward_evidence':{'version':'paired-market-offset-new-version','models':{'shots_market_offset_v1':{'hypothetical_selections':{'settled':15,'roi':.0916}}},'status':'ACTIVE','paired_fixtures':57}}]}}
        text=w.model_watchlist_text(payload)
        self.assertIn('+9.2%',text);self.assertIn('settled 15',text);self.assertNotIn('SNAPSHOT_UNAVAILABLE',text)
    def test_missing_calibrated_evidence_does_not_claim_zero_roi(self):
        text=w.model_watchlist_text({'model_review_watchlist':{'schema_version':1,'candidates':[{'id':'shots_market_offset_v1'}]}})
        self.assertIn('awaiting evidence',text)
if __name__=='__main__':unittest.main()
