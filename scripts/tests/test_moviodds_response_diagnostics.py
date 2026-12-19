import json
import unittest

import requests
from unittest.mock import Mock, patch

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import moviodds_prices as m


class ResponseDiagnosticsTests(unittest.TestCase):
    def test_bad_board_responses_report_safe_specific_reasons(self):
        cases = (
            (b'<html>PRIVATE_BODY</html>', 'INVALID_JSON'),
            (b'[]', 'UNEXPECTED_JSON_TYPE'),
            (json.dumps({'site': 'PRIVATE_BODY'}).encode(), 'BET365_COM_NOT_CONFIRMED'),
            (b'x' * 8_000_001, 'RESPONSE_BYTE_LIMIT'),
        )
        for body, reason in cases:
            with self.subTest(reason=reason):
                response = Mock(status_code=200)
                response.iter_content.return_value = iter((body,))
                get = Mock(return_value=response)
                with patch.object(m, 'request_headers', return_value={'X-API-Key': 'PRIVATE_KEY'}):
                    with self.assertLogs(m.__name__, 'WARNING') as logs:
                        events, receipt = m.capture('soccer', force=True, get=get)
                self.assertEqual(events, [])
                self.assertEqual(receipt['status'], 'SOURCE_FAILED')
                self.assertEqual(receipt['errors'], ['ValueError'])
                self.assertEqual(receipt['failure_detail'],
                                 {'stage': 'board_read', 'reason': reason, 'http_status': 200})
                get.assert_called_once()
                response.close.assert_called_once()
                output = str(receipt) + '\n'.join(logs.output)
                self.assertIn(reason, '\n'.join(logs.output))
                self.assertNotIn('PRIVATE_BODY', output)
                self.assertNotIn('PRIVATE_KEY', output)

    def test_non_board_exception_retains_stage_without_exception_text(self):
        with patch.object(m, 'download', return_value={'site': 'com'}):
            with patch.object(m, 'normalize', side_effect=ValueError('PRIVATE_MESSAGE')):
                with self.assertLogs(m.__name__, 'WARNING') as logs:
                    _, receipt = m.capture('soccer', force=True)
        self.assertEqual(receipt['failure_detail'], {'stage': 'normalization', 'reason': 'ValueError'})
        self.assertNotIn('PRIVATE_MESSAGE', str(receipt) + str(logs.output))

    def test_http_failure_keeps_status_and_reason(self):
        response = Mock(status_code=429)
        with patch.object(m, 'request_headers', return_value={}):
            with self.assertLogs(m.__name__, 'WARNING') as logs:
                _, receipt = m.capture('soccer', force=True, get=Mock(return_value=response))
        self.assertEqual(receipt['errors'], ['MOVIODDS_RATE_LIMITED'])
        self.assertEqual(receipt['http_status'], 429)
        self.assertIn('MOVIODDS_RATE_LIMITED', '\n'.join(logs.output))

    def test_transport_error_does_not_log_request_text(self):
        get = Mock(side_effect=requests.Timeout('SENSITIVE_URL'))
        with patch.object(m, 'request_headers', return_value={}):
            with self.assertLogs(m.__name__, 'WARNING') as logs:
                _, receipt = m.capture('soccer', force=True, get=get)
        self.assertEqual(receipt['failure_detail'], {'stage': 'board_read', 'reason': 'Timeout'})
        self.assertNotIn('SENSITIVE_URL', str(receipt) + str(logs.output))
