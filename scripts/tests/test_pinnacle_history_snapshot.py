import sys,unittest,tempfile,importlib.util,csv,copy,ast
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
W=Path(__file__).resolve().parents[1];R=W.parent;sys.path[:0]=[str(R/'scripts'),str(R)]
def load(name,file):
 spec=importlib.util.spec_from_file_location(name,W/file);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
H=load('history','pinnacle-capture-history.py');S=load('scraper','pinnacle-scrape-odds.py')
class HistoryTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.stamp=datetime(2026,11,3,19,55,tzinfo=timezone.utc)
  self.rows=[dict(player1_name='Player A',player2_name='Player B',league='ATP',match_date='2026-11-04',league_name='ATP Paris - R1',odds1=1.8,odds2=2.1,spread_line=-2.5,spread_odds1=1.9,spread_odds2=1.95,kickoff_iso='2026-11-04T10:00:00Z')]
 def tearDown(self):self.temp.cleanup()
 def test_same_fetch_recorded_without_network_or_mutation(self):
  before=copy.deepcopy(self.rows)
  with patch.object(H,'DATA_DIR',self.root),patch.object(S,'_api_get',side_effect=AssertionError('extra odds request')),patch.object(H.requests.sessions.Session,'request',side_effect=AssertionError('extra request')):
   p=S.append_forecast_price_history(self.rows,self.stamp,H)
  with p.open(newline='') as f:rows=list(csv.DictReader(f))
  self.assertEqual(self.rows,before);self.assertEqual(rows[0]['odds1'],'1.8');self.assertEqual(rows[0]['kickoff_iso'],before[0]['kickoff_iso']);self.assertEqual(rows[0]['captured_at'],self.stamp.isoformat());self.assertEqual(rows[0]['capture_mode'],'daily_forecast')
 def test_existing_snapshot_never_overwritten(self):
  with patch.object(H,'DATA_DIR',self.root):
   p=H.save_local_csv(H.build_history_rows(self.rows,self.stamp,'daily'),self.stamp);original=p.read_bytes()
   with self.assertRaises(FileExistsError):H.save_local_csv(H.build_history_rows([{**self.rows[0],'odds1':8}],self.stamp,'daily'),self.stamp)
   self.assertEqual(p.read_bytes(),original)
 def test_daily_main_handoff_before_publish_and_without_extra_fetch(self):
  events=[]
  with patch.object(S,'scrape_pinnacle',side_effect=lambda:(events.append('fetch') or self.rows)),patch.object(S,'save_csv',side_effect=lambda rows:events.append('csv')),patch.object(S,'append_forecast_price_history',side_effect=lambda rows:events.append('history')),patch.object(S,'upsert_to_supabase',side_effect=lambda rows:events.append('publish')),patch.object(S,'scrape_outrights',return_value=[]),patch.object(S,'DRY_RUN',False),patch.object(S,'VERBOSE',False),patch.object(S,'LIST_LEAGUES_ONLY',False),patch.object(S,'LIST_MARKET_TYPES',False),patch.object(S,'SUPABASE_URL','https://example.invalid'),patch.object(S,'SUPABASE_KEY','test-not-a-secret'):
   S.main()
  self.assertEqual(events,['fetch','csv','history','publish'])

if __name__=='__main__':unittest.main()
