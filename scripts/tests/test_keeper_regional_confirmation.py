import importlib
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import goalkeeper_quote_integrity as integrity
import moviodds_gk_verification as verifier
alerts=importlib.import_module('goalkeeper-saves-alerts')


class DisputedKeeperOdds(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,28,23,45,tzinfo=timezone.utc)
        self.stamp=(self.now-timedelta(minutes=1)).isoformat()
        self.proof=dict(version=integrity.VERIFICATION_VERSION,site='com',fixture_id='203560064',
                        event_id='71945442',market_id='177703',sel_id='550900843',player='Maduka Okoye',
                        line=2.5,odds_decimal=2.10,board_polled_at=self.stamp,live_polled_at=self.stamp,
                        verified_at=self.now.isoformat(),verification_kind='regional_agreement')
        self.row=dict(bookmaker='Bet365',home_team='Udinese',away_team='Fiorentina',
                      goalkeeper='Maduka Okoye',event_id='71945442',side='over',line='2.5',
                      odds_decimal='2.1000',captured_at=self.stamp,quote_verification=json.dumps(self.proof))

    def test_disputed_quote_cannot_be_scored_settled_or_displayed(self):
        self.assertFalse(integrity.verified_quote(self.row))
        self.assertTrue(integrity.current_quote_issue(self.row))
        self.assertEqual(integrity.recorded_quote_issue(self.row),integrity.REGIONAL_INCIDENT)
        self.assertEqual(integrity.annotate_records([self.row])[0]['integrity_status'],'quote_quarantined')
        for display in (False,True):
            for mode in ('cache','live-fetch'):
                quotes,why=verifier.reconcile({'id':'203560064'},{'source':mode},'71945442',
                                               self.now,display_only=display)
                self.assertEqual(quotes,[])
                self.assertIn(integrity.REGIONAL_INCIDENT,why)
        del self.proof['verification_kind']
        self.assertFalse(integrity.verified_quote({**self.row,'quote_verification':self.proof}))
        self.assertFalse(integrity.withdrawn_keeper_price({**self.row,'bookmaker':'Grosvenor'}))

    def test_receipt_edit_is_idempotent_and_keeps_original_odds_and_delivery(self):
        item=dict(status='sent',message_id=7,signal=self.row)
        entries={'bad':item, 'other':dict(status='sent',message_id=8,signal={**self.row,'bookmaker':'Grosvenor'})}
        def edit(url,json,timeout):
            self.assertTrue(url.endswith('/editMessageText'))
            self.assertEqual(json['message_id'],7)
            return Mock(status_code=200,json=lambda:{'ok':True,'result':dict(message_id=7,text=json['text'])})
        save=Mock()
        with patch.object(alerts.requests,'post',side_effect=edit) as http:
            for _ in range(2):
                self.assertEqual(alerts.withdraw_disputed_alerts(entries,'bot','chat',save),0)
            http.assert_called_once()
        save.assert_called_once()
        self.assertEqual(item['status'],'sent')
        self.assertTrue(item['withdrawn_at'])
        self.assertEqual(item['signal']['odds_decimal'],'2.1000')

    def test_failed_edit_retries_only_the_original_message(self):
        entries={'bad':dict(status='sent',message_id=7,signal=self.row)}
        save=Mock()
        with patch.object(alerts.requests,'post',return_value=Mock(status_code=403,json=lambda:{'ok':False})):
            self.assertEqual(alerts.withdraw_disputed_alerts(entries,'bot','chat',save),1)
        self.assertNotIn('withdrawn_at',entries['bad'])
        save.assert_not_called()
