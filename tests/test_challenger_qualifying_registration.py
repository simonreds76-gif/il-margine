"""Registration guard of the Challenger qualifying source comparison (registered 17 Nov 2026)."""
import hashlib, json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

S = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(S))
import challenger_qualifying_source as q
from frozen_paper_common import digest

NOW = datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Registration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'scripts').mkdir()
        self.folder = self.root / q.REL
        self.folder.mkdir(parents=True)
        for name in q.PIN:
            (self.root / 'scripts' / name).write_text(f'# {name} v1\n', encoding='utf-8')
        (self.folder / 'registration.md').write_text('registered\n', encoding='utf-8')
        self.reg = q.register(self.root, NOW)              # writes registration.json on first use

    def tearDown(self):
        self.tmp.cleanup()

    def change(self, name, text):
        before = sha(f'# {name} v1\n')
        (self.root / 'scripts' / name).write_text(text, encoding='utf-8')
        return before, sha(text)

    def amend(self, filename, **fields):
        (self.folder / filename).write_text(json.dumps({'baseline': digest(self.reg), **fields}), encoding='utf-8')

    def test_unchanged_sources_pass(self):
        self.assertEqual(q.register(self.root, NOW)['dependencies'], self.reg['dependencies'])

    def test_an_unrecorded_change_stops_the_run(self):
        self.change('tennis_pricing_context.py', '# altitude fix\n')
        with self.assertRaisesRegex(ValueError, 'registered_source_changed'):
            q.register(self.root, NOW)

    def test_the_existing_spacing_amendment_still_works(self):
        before, after = self.change('challenger_qualifying_source.py', '# spacing\n')
        self.amend('exact-name-spacing-amendment.json', before=before, after=after)
        q.register(self.root, NOW)

    def test_both_recorded_amendments_together(self):
        b1, a1 = self.change('challenger_qualifying_source.py', '# spacing\n')
        self.amend('exact-name-spacing-amendment.json', before=b1, after=a1)
        b2, a2 = self.change('tennis_pricing_context.py', '# altitude fix\n')
        a3 = sha('# guard v2\n'); (self.root / 'scripts/challenger_qualifying_source.py').write_text('# guard v2\n', encoding='utf-8')
        self.amend('pricing-altitude-amendment.json', effective_at='2026-12-15T23:06:00+00:00', changes=[
            {'file': 'tennis_pricing_context.py', 'before': b2, 'after': a2},
            {'file': 'challenger_qualifying_source.py', 'before': a1, 'after': a3}])
        q.register(self.root, NOW)

    def test_an_amendment_for_the_wrong_version_is_refused(self):
        b2, a2 = self.change('tennis_pricing_context.py', '# altitude fix\n')
        self.amend('pricing-altitude-amendment.json', changes=[{'file': 'tennis_pricing_context.py', 'before': b2, 'after': sha('# other\n')}])
        with self.assertRaisesRegex(ValueError, 'registered_source_changed'):
            q.register(self.root, NOW)

    def test_an_amendment_cannot_cover_a_second_unrecorded_change(self):
        b2, a2 = self.change('tennis_pricing_context.py', '# altitude fix\n')
        self.amend('pricing-altitude-amendment.json', changes=[{'file': 'tennis_pricing_context.py', 'before': b2, 'after': a2}])
        self.change('matchup_model.py', '# silent change\n')
        with self.assertRaisesRegex(ValueError, 'registered_source_changed'):
            q.register(self.root, NOW)

    def test_the_altitude_amendment_alone_passes(self):
        b2, a2 = self.change('tennis_pricing_context.py', '# altitude fix\n')
        self.amend('pricing-altitude-amendment.json', changes=[{'file': 'tennis_pricing_context.py', 'before': b2, 'after': a2}])
        q.register(self.root, NOW)

    def test_an_amendment_against_another_registration_is_refused(self):
        b2, a2 = self.change('tennis_pricing_context.py', '# altitude fix\n')
        (self.folder / 'pricing-altitude-amendment.json').write_text(json.dumps(
            {'baseline': '0' * 64, 'changes': [{'file': 'tennis_pricing_context.py', 'before': b2, 'after': a2}]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'registered_source_changed'):
            q.register(self.root, NOW)


class PricesOnly(unittest.TestCase):
    """The half-hour price poll must not keep a registration error that a recorded amendment has resolved."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'scripts').mkdir()
        for name in q.PIN:
            (self.root / 'scripts' / name).write_text(f'# {name} v1\n', encoding='utf-8')
        self.folder = self.root / q.REL
        self.folder.mkdir(parents=True)
        (self.folder / 'registration.md').write_text('registered\n', encoding='utf-8')
        q.register(self.root, NOW)
        oc = self.root / 'data/oncourt'; oc.mkdir(parents=True)
        (oc / 'tours_atp.csv').write_text('id,name,date,rank\n', encoding='utf-8')
        (oc / 'today_atp.csv').write_text('tour_id,round_id,id1,id2,result\n', encoding='utf-8')
        (self.folder / 'report.json').write_text('{}', encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def capture(self, **state):
        (self.folder / 'capture.json').write_text(json.dumps(state), encoding='utf-8')

    def test_resolved_registration_error_is_cleared(self):
        self.capture(state='REGISTERED_SOURCE_CHANGED', error='registered_source_changed')
        out = q.run(self.root, prices_only=True)['capture']
        self.assertIsNone(out.get('error'))
        self.assertEqual(out['state'], 'AWAITING_FULL_CAPTURE')

    def test_other_errors_wait_for_the_full_capture(self):
        self.capture(state='REPLAY_FAILED', error='replay_mismatch')
        out = q.run(self.root, prices_only=True)['capture']
        self.assertEqual((out['state'], out['error']), ('REPLAY_FAILED', 'replay_mismatch'))

    def test_an_unresolved_change_is_still_reported(self):
        self.capture(state='CAPTURING', error=None)
        (self.root / 'scripts/matchup_model.py').write_text('# silent change\n', encoding='utf-8')
        out = q.run(self.root, prices_only=True)['capture']
        self.assertEqual((out['state'], out['error']), ('REGISTERED_SOURCE_CHANGED', 'registered_source_changed'))


if __name__ == '__main__':
    unittest.main()
