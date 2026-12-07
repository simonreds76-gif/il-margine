import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module
r = load('goalscorer-live-penalty-review')
a = load('club-penalty-review-alert')
from penalty_alert_reviews import ticket_id

class RecoveryTests(unittest.TestCase):
    def team(self, name='First Player', pid=1):
        return {'starters': [{'id':pid,'name':name}] + [{'id':i,'name':f'Other {i}'} for i in range(2,12)], 'subs':[], 'unavailable':[]}

    def timeline(self, team, events=None, standard=True):
        return r._attach_match_timeline(team, {'lineup':{'lineupType':'standard' if standard else 'predicted'},
            'matchFacts':{'events':{'ongoing':False,'events':events or []}}}, True, True)

    def test_confirmed_absence_is_not_missing_timeline(self):
        team=self.timeline(self.team())
        present,proof=r._on_pitch_at(team,'Absent Striker',40)
        self.assertFalse(present);self.assertEqual(proof['reason'],'absent_from_matchday_squad')
        self.assertEqual(len(proof['squad_player_ids']),11)
        self.assertIsNone(r._on_pitch_at(self.timeline(self.team(),standard=False),'Absent Striker',40)[0])
        self.assertIsNone(r._on_pitch_at(team,'Different Player',40)[0])
        self.assertIsNone(r._on_pitch_at(team,'',40)[0])
        for displayed, full in [('Gabriel','Gabriel Magalhaes'),('Rodri','Rodrigo Hernandez')]:
            self.assertIsNone(r._on_pitch_at(self.timeline(self.team(displayed)),full,40)[0])

    def test_quoted_given_name_needs_one_exact_full_name_on_the_same_team(self):
        registered = 'Antonio “Toni” Martínez'
        for shown in ('Toni Martínez', 'Antonio Martínez'):
            team = self.timeline(self.team(shown, 640123))
            present, proof = r._on_pitch_at(team, registered, 55)
            self.assertIs(present, True)
            self.assertEqual(proof['player_id'], 640123)
        team = self.team('Toni Martínez', 640123)
        team['subs'] = [{'id': 999, 'name': 'Antonio Martínez'}]
        self.assertIsNone(r._on_pitch_at(self.timeline(team), registered, 55)[0])
        for other in ('Antonio Blanco', 'Toni Martínez García', 'Antonio García Martínez'):
            self.assertIsNone(r._on_pitch_at(self.timeline(self.team(other)), registered, 55)[0])

    def test_alias_is_bound_to_exact_provider_id(self):
        for name,pid,alias in [('Raúl García',1094778,'Raúl García de Haro'),('Jaden Philogene-Bidace',1089645,'Jaden Philogene')]:
            self.assertTrue(r._on_pitch_at(self.timeline(self.team(name,pid)),alias,30)[0])
            self.assertIsNone(r._on_pitch_at(self.timeline(self.team(name,999)),alias,30)[0])

    def test_registered_absence_distinguishes_full_given_names(self):
        team=self.team()
        team['subs']=[{'id':772168,'name':'Josep Martinez','firstName':'Josep','lastName':'Martinez'}]
        verified=self.timeline(team)
        present,proof=r._on_pitch_at(verified,'Lautaro Martinez',90,7)
        self.assertFalse(present)
        self.assertEqual(proof['registered_player_id'],'690230')
        self.assertEqual(proof['reason'],'absent_from_matchday_squad')
        self.assertIsNone(r._on_pitch_at(verified,'Mauro Martinez',90,7)[0])
        self.assertIsNone(r._on_pitch_at(self.timeline(team,standard=False),'Lautaro Martinez',90,7)[0])
        for given in ('L','Lautaro',''):
            ambiguous=self.team()
            ambiguous['subs']=[{'id':772168,'name':f'{given} Martinez','firstName':given,'lastName':'Martinez'}]
            if given == 'Lautaro':
                # The exact display name is an existing resolver path; test the
                # guarded ambiguity path with the provider's abbreviated name.
                ambiguous['subs'][0]['name']='L. Martinez'
            self.assertIsNone(r._on_pitch_at(self.timeline(ambiguous),'Lautaro Martinez',90,7)[0])
        self.assertTrue(r._on_pitch_at(self.timeline(self.team('Lautaro Martinez',690230)), 'Lautaro Martinez',90,7)[0])

    def test_added_time_is_preserved_and_exact_ties_remain_unknown(self):
        team=self.team();team['subs']=[{'id':12,'name':'Backup Player'}]
        team=self.timeline(team,[{'type':'Substitution','isHome':True,'time':90,'overloadTime':1,'swap':[{'id':12},{'id':1}]}])
        self.assertTrue(r._on_pitch_at(team,'First Player',90,0)[0])
        self.assertFalse(r._on_pitch_at(team,'Backup Player',90,0)[0])
        self.assertIsNone(r._on_pitch_at(team,'First Player',90,1)[0])
        self.assertFalse(r._on_pitch_at(team,'First Player',90,2)[0])
        self.assertTrue(r._on_pitch_at(team,'Backup Player',90,2)[0])

    def test_curated_given_alias_uses_actual_timeline(self):
        team=self.team('Anastasios Douvikas',873270)
        team['subs']=[{'id':12,'name':'Backup Player'}]
        team=self.timeline(team,[{'type':'Substitution','isHome':True,'time':74,'swap':[{'id':12},{'id':873270}]}])
        self.assertTrue(r._on_pitch_at(team,'Tasos Douvikas',43)[0])
        self.assertFalse(r._on_pitch_at(team,'Tasos Douvikas',80)[0])
        self.assertIsNone(r._on_pitch_at(team,'Tasos Douvikas',74)[0])
        self.assertIsNone(r._on_pitch_at(team,'Dimitris Douvikas',43)[0])

    def test_curated_full_alias_and_ambiguous_alias(self):
        self.assertTrue(r._on_pitch_at(self.timeline(self.team('Joseph Willock',99)),'Joe Willock',40)[0])
        team=self.team('Anastasios Douvikas',873270)
        team['subs']=[{'id':999,'name':'Anastasios Douvikas'}]
        self.assertIsNone(r._on_pitch_at(self.timeline(team),'Tasos Douvikas',43)[0])

    def test_registered_absence_is_club_scoped_despite_shared_token(self):
        team=self.team('Pedro Neto',843040);team['id']=8455
        present,proof=r._on_pitch_at(self.timeline(team),'João Pedro',64)
        self.assertIs(present,False)
        self.assertEqual(proof['registered_player_id'],'1021382')
        self.assertEqual(proof['reason'],'absent_from_matchday_squad')
        team['id']=999
        self.assertIsNone(r._on_pitch_at(self.timeline(team),'João Pedro',64)[0])

    def test_registered_absence_still_requires_complete_actual_squad(self):
        team=self.team('Pedro Neto',843040);team['id']=8455
        self.assertIsNone(r._on_pitch_at(self.timeline(team,standard=False),'João Pedro',64)[0])
        team['starters'].pop()
        self.assertIsNone(r._on_pitch_at(self.timeline(team),'João Pedro',64)[0])

    def test_registered_identity_conflict_is_not_absence(self):
        team=self.team('João Pedro',999);team['id']=8455
        present,proof=r._on_pitch_at(self.timeline(team),'João Pedro',64)
        self.assertIsNone(present)
        self.assertEqual(proof['reason'],'registered_player_identity_conflict')

    def test_registered_player_presence_and_bench_still_use_timeline(self):
        team=self.team('João Pedro',1021382);team['id']=8455
        self.assertTrue(r._on_pitch_at(self.timeline(team),'João Pedro',64)[0])
        team=self.team('Pedro Neto',843040);team['id']=8455
        team['subs']=[{'id':1021382,'name':'João Pedro'}]
        team=self.timeline(team,[{'type':'Substitution','isHome':True,'time':70,'swap':[{'id':1021382},{'id':843040}]}])
        self.assertFalse(r._on_pitch_at(team,'João Pedro',64)[0])
        self.assertTrue(r._on_pitch_at(team,'João Pedro',80)[0])

    def test_empty_hierarchy_slot_is_not_missing_player(self):
        row={k+'_on_pitch_at_penalty':'Not assigned - hierarchy slot empty' for k in ('primary','secondary','tertiary')}
        row['actual_taker_on_pitch_at_penalty']='Yes - started'
        self.assertTrue(a.has_reliable_pitch_context(row))
        row['primary_pre_match']='Someone Named'
        self.assertFalse(a.has_reliable_pitch_context(row))

    def test_closed_and_delivered_tickets_survive_context_repair(self):
        row={'date':'2026-10-17','league':'epl','team':'Ipswich Town','opponent':'Manchester City','actual_taker':'Zian Flemming','review_priority':'high'}
        identity=ticket_id(row)
        for k in ('primary','secondary','tertiary','actual_taker'):
            row[k+'_on_pitch_at_penalty']='No - bench' if k!='actual_taker' else 'Yes - started'
        self.assertEqual(ticket_id(row),identity)
        self.assertEqual(a.new_actionable_rows([row],[],reviews={'tickets':{identity:{'status':'done'}}}),[])
        self.assertEqual(a.new_actionable_rows([row],[],alerted_identities={a.row_identity(row)}),[])
        self.assertEqual(len(a.new_actionable_rows([row],[])),1)

    def test_admin_order_applies_only_when_known_before_match(self):
        old={'primary':'Old Player','secondary':'','tertiary':'','_generated_at':'2026-10-16','_approved_override':{'primary':'New Player','secondary':'','tertiary':'','_generated_at':'2026-10-18T09:05:00Z'}}
        self.assertEqual(r._apply_hierarchy_fallback({},old,'2026-10-17T13:30:00Z')['primary'],'Old Player')
        self.assertEqual(r._apply_hierarchy_fallback({},old,'2026-10-19T13:30:00Z')['primary'],'New Player')
        self.assertEqual(r._apply_hierarchy_fallback({'primary':'Captured Player'},old,'2026-10-19T13:30:00Z')['primary'],'New Player')

    def test_wrong_fixture_html_cannot_be_accepted(self):
        with patch.object(r,'_fetch_json',side_effect=[ValueError('unavailable'),{'pageUrl':'/shared#1'}]),patch.object(r,'_fetch_text',return_value='x'),patch.object(r,'_extract_next_payload',return_value={'props':{'pageProps':{'general':{'matchId':2}}}}):
            with self.assertRaisesRegex(ValueError,'another fixture'):r._fetch_match_payload(1)

    def test_newer_public_file_is_not_backdated_into_missing_context(self):
        for at in ('','2026-10-18','2026-10-17','2026-10-17T15:00:00Z','2026-10-17T12:00:00'):
            row=r._apply_hierarchy_fallback({}, {'primary':'New Player','_generated_at':at},'2026-10-17T13:30:00Z')
            self.assertNotIn('primary',row)
            self.assertTrue(row['_hierarchy_unrecorded'])
        row=r._apply_hierarchy_fallback({}, {'primary':'Old Player','_generated_at':'2026-10-16'},'2026-10-17T13:30:00Z')
        self.assertEqual(row['primary'],'Old Player')

    def test_saved_exact_fixture_order_survives_later_editorial_change(self):
        row={'date':'2026-10-17','team':'Club','opponent':'Opponent','primary_pre_match':'Original Player','context_generated_at':'2026-10-16','event_evidence':[{'match_id':'123'}]}
        with patch.object(r,'_load_json',return_value={'rows':[row]}):
            saved=r._saved_hierarchy_map(Path('unused'),str.lower)
        self.assertNotIn(('124','2026-10-17','club','opponent'),saved)
        context=r._apply_hierarchy_fallback({},saved[('123','2026-10-17','club','opponent')],'2026-10-17T13:30:00Z')
        context=r._apply_hierarchy_fallback(context,{'primary':'New Player','_generated_at':'2026-10-18'},'2026-10-17T13:30:00Z')
        self.assertEqual(context['primary'],'Original Player')
        self.assertNotIn('_hierarchy_unrecorded',context)
        with patch.object(r,'_load_json',return_value={'rows':[row,{**row,'primary_pre_match':'Conflicting Player'}]}):
            self.assertEqual(r._saved_hierarchy_map(Path('unused'),str.lower),{})

    def test_only_the_taker_and_higher_ranked_slots_must_be_resolved(self):
        # Osasuna v Elche, 6 Dec: Budimir (primary) scored; the secondary's
        # listed name could not be matched to the match report squad.
        row={'actual_role_pre_match':'primary','primary_pre_match':'Ante Budimir',
             'secondary_pre_match':'Raúl García de Haro','tertiary_pre_match':'Aimar Oroz',
             'primary_on_pitch_at_penalty':"Yes - started, off 73'",
             'secondary_on_pitch_at_penalty':'Unknown - missing or ambiguous player',
             'tertiary_on_pitch_at_penalty':"Yes - started, off 86'",
             'actual_taker_on_pitch_at_penalty':"Yes - started, off 73'"}
        self.assertTrue(a.has_reliable_pitch_context(row))
        # Atlético v Betis: the secondary scored with the primary on; the tertiary is irrelevant.
        row.update(actual_role_pre_match='secondary',secondary_on_pitch_at_penalty="Yes - bench, on 73'",
                   tertiary_on_pitch_at_penalty='Unknown - missing or ambiguous player')
        self.assertTrue(a.has_reliable_pitch_context(row))
        # A higher-ranked slot still has to be known.
        row['primary_on_pitch_at_penalty']='Unknown - missing or ambiguous player'
        self.assertFalse(a.has_reliable_pitch_context(row))
        # An unranked taker needs every listed slot, and the taker always needs a status.
        row.update(primary_on_pitch_at_penalty='No - bench',actual_role_pre_match='none')
        self.assertFalse(a.has_reliable_pitch_context(row))
        row.update(actual_role_pre_match='primary',actual_taker_on_pitch_at_penalty='Unknown - missing or ambiguous player')
        self.assertFalse(a.has_reliable_pitch_context(row))

if __name__=='__main__':unittest.main()
