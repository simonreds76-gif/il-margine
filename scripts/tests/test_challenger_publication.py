import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import challenger_publication as cp


def release(root, matches):
    row = ['match-a','2026-11-28',0,1,2.1,1.8,0,0,0,0,0]
    data = dict(tour='Challenger', players=[{'id':'a'},{'id':'b'}], surfaces=['clay'],
                sources=['Closing'], events=['Test'], scores=['6-2 6-3'], matches=[row])
    if matches == 2:
        data['matches'].append(['match-b','2026-11-29',1,0,1.9,2.0,0,0,0,0,0])
    data['metadata'] = dict(matches=matches, players=2, through=data['matches'][-1][1])
    content = json.dumps(data).encode()
    version = hashlib.sha256(content).hexdigest()[:14]
    manifest = dict(**data['metadata'], version=version, indexUrl='/return-atlas/challenger/'+version+'.json')
    for path, body in [(cp.POINTER,json.dumps(manifest).encode()),(cp.PUBLIC_POINTER,json.dumps(manifest).encode()),
                       (cp.index_path(manifest),content)]:
        (root/path).parent.mkdir(parents=True,exist_ok=True)
        (root/path).write_bytes(body)
    return manifest


class ChallengerPublicationTests(unittest.TestCase):
    def test_new_results_reach_both_pointers_and_retry_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); source=root/'source'; candidate=root/'candidate'
            before=release(source,1); after=release(candidate/'release',2)
            with patch.object(cp,'build') as build:
                self.assertEqual(cp.prepare(source,candidate,root,'2026-11-30'),(after,True))
                build.assert_called_once_with(candidate/'oncourt',root,candidate/'release','2026-11-30',public_players={'a','b'})
                release(source,2)
                self.assertEqual(cp.prepare(source,candidate,root,'2026-11-30'),(after,False))
                release(candidate/'release',1)
                with self.assertRaisesRegex(ValueError,'Previously published'):
                    cp.prepare(source,candidate,root,'2026-11-30')
            self.assertNotEqual(before['version'],after['version'])

    def test_a_player_keeps_the_id_he_is_public_under(self):
        # On 31 December 2026 the odds source first listed four players who were already public under the results id
        keep=cp.keep_player
        self.assertEqual(keep('vbt-65423','100693',atlas=set(),public={'oc-100693'}),'oc-100693')
        self.assertEqual(keep('vbt-65423','100693',atlas={'vbt-65423'},public={'oc-100693'}),'oc-100693')
        self.assertEqual(keep('vbt-7','9',atlas={'oc-9'},public=set()),'oc-9')              # public in the ATP archive only
        self.assertEqual(keep('vbt-7','9',atlas={'oc-9','vbt-7'},public=set()),'vbt-7')
        self.assertEqual(keep('vbt-7','9',atlas=set(),public={'vbt-7'}),'vbt-7')

    def test_public_verification_reads_index_and_checks_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); manifest=release(root,2)
            get=lambda path: (root/'public'/path.lstrip('/')).read_bytes()
            self.assertEqual(cp.public_version(get),manifest['version'])
            (root/cp.index_path(manifest)).write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'hash'):
                cp.public_version(get)
            with self.assertRaises(ValueError):
                cp.index_path(dict(manifest,indexUrl='/other.json'))
