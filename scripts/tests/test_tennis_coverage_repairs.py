import csv,importlib.util,json,pathlib,sys,tempfile,unittest
from datetime import datetime,timezone
from unittest.mock import patch
R=pathlib.Path(__file__).resolve().parents[2];S=R
sys.dont_write_bytecode=True;sys.path[:0]=[str(S/'scripts'),str(R/'scripts'),str(R)]
import tennis_tournament_identity as identity
import tennis_refresh_freshness as fresh
spec=importlib.util.spec_from_file_location('compare_fixed',S/'scripts/tennis-props-compare-bet365.py');compare=importlib.util.module_from_spec(spec);spec.loader.exec_module(compare)

def csvfile(p,rows,fields=None):
 p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields or list(rows[0]));w.writeheader();w.writerows(rows)

class EditionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name);self.folder=self.root/'data/oncourt'
  self.tour=dict(id='21364',name='Nitto ATP Finals - Turin',date='2026-11-16',rank='3')
  self.fixture=dict(tour_id='21364',player1_id='68074',player2_id='29939',round_id='8',result='',live='')
  self.line=dict(date='2026-11-16',tour='ATP',tournament='Finals',player='Carlos Alcaraz',opponent='Frances Tiafoe')
  self.board=dict(self.line,tournament='Turin',tour_id='21364',player_id='68074',opponent_id='29939',date='2026-11-13',generation_date='2026-11-13',schedule_status='tbd',scheduled_date='',schedule_source='oncourt_draw_undated')
  self.write()
 def write(self,fixtures=None):
  csvfile(self.folder/'tours_atp.csv',[self.tour]);csvfile(self.folder/'today_atp.csv',fixtures or [self.fixture])
 def match(self,line=None,board=None):return compare.undated_pair_candidates(line or self.line,[board or self.board],root=self.root)
 def test_finals_turin_exact_edition_three_days_ahead(self):self.assertEqual(self.match(),[self.board])
 def test_alias_variants_same_edition(self):
  for label in ['ATP Finals','Nitto ATP Finals','World Tour Finals','Masters Cup','Finals 2026']:
   with self.subTest(label=label):self.assertEqual(self.match(dict(self.line,tournament=label)),[self.board])
 def test_prior_edition_never_reused(self):self.tour['date']='2025-11-16';self.write();self.assertFalse(self.match())
 def test_wrong_explicit_year_rejected(self):self.assertFalse(self.match(dict(self.line,tournament='Finals 2025')))
 def test_same_city_challenger_not_finals(self):self.tour['name']='Turin Challenger';self.write();self.assertFalse(self.match())
 def test_nextgen_not_atp_finals(self):self.tour['name']='Next Gen ATP Finals - Turin';self.write();self.assertFalse(self.match())
 def test_wta_not_atp(self):self.assertFalse(self.match(dict(self.line,tour='WTA')))
 def test_other_city_not_global_alias(self):self.tour['name']='Nitto ATP Finals - London';self.write();self.assertFalse(self.match())
 def test_wrong_native_player_rejected(self):self.assertFalse(self.match(board=dict(self.board,player_id='999')))
 def test_placeholder_or_surname_not_sufficient(self):
  for name in ['Alcaraz','Unknown Player','']:
   with self.subTest(name=name):self.assertFalse(self.match(dict(self.line,player=name)))
 def test_ambiguous_native_round_rejected(self):self.write([self.fixture,dict(self.fixture,round_id='12')]);self.assertFalse(self.match())
 def test_completed_or_live_rejected(self):
  for change in [dict(result='6-3 6-4'),dict(live='1')]:
   self.fixture.update(result='',live='');self.fixture.update(change);self.write();self.assertFalse(self.match())
 def test_schedule_cache_refreshes_after_update(self):
  self.fixture['result']='w/o';self.write();self.assertFalse(self.match())
  self.fixture['result']='';self.write();self.assertTrue(self.match())
 def test_duplicate_board_pair_not_silently_chosen(self):self.assertEqual(len(compare.undated_pair_candidates(self.line,[self.board,self.board],root=self.root)),2)
 def test_existing_exact_label_behavior_preserved(self):self.assertTrue(self.match(dict(self.line,tournament='Turin')))
 def test_dated_board_does_not_get_extended(self):self.assertFalse(self.match(board=dict(self.board,scheduled_date='2026-11-13')))

class NonplayedTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.folder=pathlib.Path(self.tmp.name)/'data/oncourt';self.folder.mkdir(parents=True)
  self.clock=datetime(2026,11,13,23,10,tzinfo=timezone.utc)
  self.prior={'identity':'29932:69471:21363:9','first_seen_at':'2026-11-12T10:00:00+00:00','scheduled_date':'2026-11-12','observed_dates':['2026-11-12'],'state':'RESULT_UNCONFIRMED'}
  (self.folder/'observed-result-coverage.json').write_text(json.dumps({'fixtures':[self.prior]}))
  self.row=dict(winner_id='29932',loser_id='69471',tour_id='21363',round_id='9',result='w/o',date='2026-11-12',date_source='match',status='walkover');self.write()
 def write(self,rows=None):csvfile(self.folder/'nonplayed-results_atp.csv',rows or [self.row])
 def run_health(self,games=None,stats=None):
  with patch('tennis_input_health.scheduled_candidates',return_value=([],{})):
   return fresh.expectations(self.folder,games or {},stats or {},clock=self.clock)['fixtures'][0]
 def test_verified_walkover_not_missing_result(self):
  r=self.run_health();self.assertEqual(r['state'],'NONPLAYED_RESULT_AVAILABLE');self.assertEqual(r['nonplayed_status'],'walkover');self.assertEqual(r['first_seen_at'],self.prior['first_seen_at'])
 def test_no_training_or_stat_mutation(self):
  g={};s={};self.run_health(g,s);self.assertEqual(g,{});self.assertEqual(s,{})
 def test_repeat_and_disappearing_source_preserve_verification(self):
  first=self.run_health();self.assertEqual(self.run_health(),first);(self.folder/'nonplayed-results_atp.csv').unlink();self.assertEqual(self.run_health(),first)
 def test_guessed_date_not_verified(self):self.row['date_source']='tournament_fallback';self.write();self.assertEqual(self.run_health()['state'],'RESULT_UNCONFIRMED')
 def test_unknown_status_and_bye_do_not_clear(self):
  for result,status in [('bye','unresolved'),('cancelled','unresolved'),('walkover','unresolved')]:
   self.row.update(result=result,status=status);self.write();self.assertEqual(self.run_health()['state'],'RESULT_UNCONFIRMED')
 def test_wrong_round_not_same_fixture(self):self.row['round_id']='10';self.write();self.assertEqual(self.run_health()['state'],'RESULT_UNCONFIRMED')
 def test_conflicting_source_or_played_record_held(self):
  self.write([self.row,dict(self.row,winner_id='69471',loser_id='29932')]);self.assertEqual(self.run_health()['state'],'RESULT_EVIDENCE_CONFLICT')
 def test_played_vs_walkover_held(self):self.assertEqual(self.run_health({(29932,69471,21363,9):{'date':'2026-11-12'}})['state'],'RESULT_EVIDENCE_CONFLICT')
 def test_invalid_identity_and_date_never_clear(self):
  for change in [dict(winner_id='bad'),dict(date='not-date'),dict(winner_id='69471')]:
   self.write([dict(self.row,**change)]);self.assertEqual(self.run_health()['state'],'RESULT_UNCONFIRMED')

if __name__=='__main__':unittest.main(verbosity=2)
