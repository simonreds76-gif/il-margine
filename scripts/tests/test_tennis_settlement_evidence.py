"""Regression checks for exact-ID outcomes and date-only pre-match timing."""
import csv,copy,hashlib,json,sys,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tennis_settlement_evidence as e

NOW=datetime(2026,11,13,20,tzinfo=timezone.utc)

class SettlementEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        native=self.root/'data/oncourt';native.mkdir(parents=True)
        (native/'players_atp.csv').write_text('id,name\n11,Player A\n22,Player B\n33,Replacement\n')
        (native/'tours_atp.csv').write_text('id,name\n777,Edition\n')
        self.r=dict(fixture_key='777|4|11|22',tour_id='777',round_id='4',players=['11','22'],registered_at='2026-11-01T08:00:00+00:00',quote=dict(kickoff_iso='2026-11-05T10:00:00+00:00',captured_at='2026-11-01T07:59:00+00:00'))
        self.g=dict(tour_id='777',round_id='4',winner_id='11',loser_id='22',date='2026-11-03',result='6-3 6-4')
        f=self.root/e.RELATIVE;f.mkdir(parents=True);(f/'baseline.json').write_text('{}');(f/'baseline-manifest.json').write_text(json.dumps({'sha256':hashlib.sha256((f/'baseline.json').read_bytes()).hexdigest()}))

    def resolve(self,r=None,games=None):return e.resolve(self.root,r or self.r,[self.g] if games is None else games,NOW)

    def registry(self,kind='pair_not_played'):
        f=self.root/e.RELATIVE;(f/'sources').mkdir(parents=True,exist_ok=True);p=f/'sources/source.txt';p.write_text('verified exact fixture evidence')
        row=dict(schema_version=1,fixture_key=self.r['fixture_key'],kind=kind,observed_at=NOW.isoformat(),event_date='2026-11-03',sources=[dict(file='sources/source.txt',url='https://example.org/official',sha256=hashlib.sha256(p.read_bytes()).hexdigest())],previous_sha256=None)
        if kind=='revised_schedule':row.update(revised_start='2026-11-03T18:00:00+00:00',source_published_at='2026-11-02T12:00:00+00:00',time_basis='official_not_before')
        row['sha256']=e.digest(row);(f/'registry.jsonl').write_text(json.dumps(row)+'\n');(f/'checkpoint.json').write_text(json.dumps({'last_seen_head':row['sha256']}));return f

    def test_exact_early_capture_can_settle_moved_date(self):self.assertEqual(self.resolve()['status'],'ready')
    def test_other_edition_is_never_joined(self):self.assertEqual(self.resolve(games=[{**self.g,'tour_id':'778'}])['status'],'quarantined')
    def test_other_round_is_never_joined(self):self.assertEqual(self.resolve(games=[{**self.g,'round_id':'5'}])['status'],'quarantined')
    def test_replacement_is_never_joined(self):self.assertEqual(self.resolve(games=[{**self.g,'loser_id':'33'}])['status'],'quarantined')
    def test_conflicting_results(self):self.assertEqual(self.resolve(games=[self.g,{**self.g,'result':'6-0 6-0'}])['status'],'quarantined')
    def test_missing_is_pending_not_a_void(self):self.assertEqual(self.resolve(games=[])['status'],'pending')
    def test_same_changed_day_without_schedule_held(self):
        r=copy.deepcopy(self.r);r['registered_at']='2026-11-03T00:13:00+00:00';self.assertEqual(self.resolve(r)['status'],'quarantined')
    def test_revised_official_not_before_time(self):
        self.registry('revised_schedule');r=copy.deepcopy(self.r);r['registered_at']='2026-11-03T00:13:00+00:00';self.assertEqual(self.resolve(r)['status'],'ready')
    def test_after_revised_start_held(self):
        self.registry('revised_schedule');r=copy.deepcopy(self.r);r['registered_at']='2026-11-03T18:00:01+00:00';self.assertEqual(self.resolve(r)['status'],'quarantined')
    def test_utc14_boundary(self):
        r=copy.deepcopy(self.r);r['registered_at']='2026-11-02T10:00:00+00:00';self.assertFalse(e.timing(r,self.g,NOW));r['registered_at']='2026-11-02T09:59:59+00:00';self.assertTrue(e.timing(r,self.g,NOW))
    def test_more_than_seven_days_held(self):
        r=copy.deepcopy(self.r);r['quote']['kickoff_iso']='2026-11-12T10:00:00+00:00';self.assertFalse(e.timing(r,self.g,NOW))
    def test_pair_changed_with_evidence_void(self):self.registry();self.assertEqual(self.resolve(games=[])['status'],'void')
    def test_play_conflicting_with_nonplayed_evidence_held(self):self.registry();self.assertEqual(self.resolve()['status'],'quarantined')
    def test_bad_chain_never_voids(self):
        f=self.registry();p=f/'registry.jsonl';p.write_text(p.read_text().replace('pair_not_played','walkover'));self.assertEqual(e.health(self.root)['state'],'INVALID');self.assertEqual(self.resolve(games=[])['status'],'pending')
    def test_corrupt_source_never_voids(self):
        f=self.registry();(f/'sources/source.txt').write_text('changed');self.assertEqual(e.health(self.root)['state'],'INVALID');self.assertEqual(self.resolve(games=[])['status'],'pending')
    def test_native_walkover_loaded_without_training_edit(self):
        (self.root/'data/oncourt/nonplayed-results_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date,date_source,status\n11,22,777,4,w/o,2026-11-03,match,walkover\n')
        self.assertEqual(self.resolve(games=[])['status'],'void');self.assertEqual(self.resolve()['status'],'quarantined')
    def test_tournament_fallback_date_not_actionable(self):
        (self.root/'data/oncourt/nonplayed-results_atp.csv').write_text('winner_id,loser_id,tour_id,round_id,result,date,date_source,status\n11,22,777,4,w/o,2026-11-03,tournament_fallback,walkover\n')
        self.assertEqual(self.resolve(games=[])['status'],'pending')
    def test_original_outcome_bytes_archived_once(self):
        p=self.root/'outcomes.json';p.write_bytes(b'{"old": 1}\n');e.archive_previous(self.root);e.archive_previous(self.root);files=list((self.root/'outcome-history').glob('*'));self.assertEqual(len(files),1);self.assertEqual(files[0].read_bytes(),p.read_bytes())
    def test_missing_registry_reports_missing(self):self.assertEqual(e.health(self.root)['state'],'MISSING')
    def test_damaged_baseline_blocks_before_write(self):
        f=self.registry();(f/'baseline.json').write_text('changed');self.assertEqual(e.health(self.root)['baseline_state'],'INVALID')
        with self.assertRaises(ValueError):e.require_valid(self.root)
    def test_truncated_chain_rejected_after_append(self):
        f=self.registry();p=f/'registry.jsonl';old=p.read_text();row=json.loads(old);row['previous_sha256']=row['sha256'];row['fixture_key']='777|5|11|22';row.pop('sha256');row['sha256']=e.digest(row);p.write_text(old+json.dumps(row)+'\n');e.require_valid(self.root);p.write_text(old)
        self.assertEqual(e.health(self.root)['state'],'INVALID')
    def test_append_preserves_existing_void_bytes(self):
        f=self.registry();before=self.resolve(games=[]);p=f/'registry.jsonl';old=p.read_text();row=json.loads(old);row['previous_sha256']=row['sha256'];row['fixture_key']='777|5|11|22';row.pop('sha256');row['sha256']=e.digest(row);p.write_text(old+json.dumps(row)+'\n');self.assertEqual(before,self.resolve(games=[]))
    def test_original_capture_digest_change_held(self):
        f=self.registry();base={'lane':{self.r['fixture_key']:{'capture_digest':e.digest(self.r),'outcome':{'status':'settled','winner_id':'11'}}}};(f/'baseline.json').write_text(json.dumps(base));(f/'baseline-manifest.json').write_text(json.dumps({'sha256':hashlib.sha256((f/'baseline.json').read_bytes()).hexdigest()}));r=copy.deepcopy(self.r);r['registered_at']='2026-11-01T09:00:00+00:00';self.assertEqual(e.preserved(self.root,'lane',r)['status'],'quarantined')

class TerminalEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.folder=Path(self.tmp.name)
        self.old={'f':dict(status='settled',score='6-3 6-4',y=1)}
        self.new=copy.deepcopy(self.old);self.new['f']['first_points']=[dict(wins=40,points=60),dict(wins=35,points=50)]
    def test_late_statistics_are_added_and_audited(self):
        self.assertEqual(len(e.validate_terminal_update(self.folder,self.old,self.new)),1)
        e.validate_terminal_update(self.folder,self.old,self.new)
        self.assertEqual(len(list((self.folder/'outcome-enrichments').glob('*.json'))),1)
    def test_identical_repeat_needs_no_amendment(self):
        self.assertEqual(e.validate_terminal_update(self.folder,self.new,self.new),[])
    def test_changed_existing_fields_fail(self):
        for key,value in [('score','6-0 6-0'),('y',0),('status','void'),('first_points',[])]:
            with self.subTest(field=key):
                altered=copy.deepcopy(self.new);altered['f'][key]=value
                with self.assertRaises(ValueError):e.validate_terminal_update(self.folder,self.new,altered)
    def test_removed_terminal_record_fails(self):
        with self.assertRaises(ValueError):e.validate_terminal_update(self.folder,self.old,{})
    def test_unknown_added_field_fails(self):
        self.new['f']['unknown']=1
        with self.assertRaises(ValueError):e.validate_terminal_update(self.folder,self.old,self.new)
    def test_missing_statistics_status_may_be_added(self):
        self.new=copy.deepcopy(self.old);self.new['f']['first_points_status']='unavailable'
        self.assertEqual(len(e.validate_terminal_update(self.folder,self.old,self.new)),1)

if __name__=='__main__':unittest.main()
