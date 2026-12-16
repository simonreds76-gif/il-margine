import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
spec = importlib.util.spec_from_file_location('refresh', ROOT / 'scripts/refresh-manager-atlas.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
pspec = importlib.util.spec_from_file_location('pack', ROOT / 'scripts/package-manager-release.py')
pack = importlib.util.module_from_spec(pspec); pspec.loader.exec_module(pack)


class ManagerIdentityCarryTests(unittest.TestCase):
    """The live site check refuses any release that drops or reorders a public manager."""

    def test_refresh_keeps_prior_order_and_verified_appointments_without_matches(self):
        prior = [{'id': 'mgr-2', 'name': 'B'}, {'id': 'mgr-1', 'name': 'A', 'extra': 1}, {'id': 'mgr-old', 'name': 'Old'}]
        registry = [
            {'id': 'mgr-1', 'name': 'A'}, {'id': 'mgr-2', 'name': 'B'}, {'id': 'mgr-3', 'name': 'C'},
            {'id': 'mgr-new', 'name': 'New', 'status': 'appointment_verified'},
            {'id': 'mgr-unused', 'name': 'Unused', 'status': 'context_verified'},
        ]
        merged = mod.merge_managers(prior, registry, {'mgr-1', 'mgr-3'})
        self.assertEqual([m['id'] for m in merged], ['mgr-2', 'mgr-1', 'mgr-old', 'mgr-3', 'mgr-new'])
        self.assertEqual(merged[1], prior[1])

    def test_published_archive_lists_every_verified_appointment(self):
        registry = json.loads((ROOT / 'scripts/config/manager-atlas-identities.json').read_text(encoding='utf-8'))
        manifest = json.loads((ROOT / 'src/data/manager-atlas-release.json').read_text(encoding='utf-8'))
        archive = pack.unpack(json.loads((ROOT / 'public' / manifest['indexUrl'].lstrip('/')).read_text(encoding='utf-8')))
        listed = [m['id'] for m in archive['managers']]
        wanted = [m['id'] for m in registry['managers'] if m.get('status') == 'appointment_verified']
        self.assertTrue(wanted, 'expected the reviewed 13 December appointments')
        self.assertEqual([i for i in wanted if i not in listed], [])
        self.assertEqual(manifest['managers'], len(listed))


if __name__ == '__main__':
    unittest.main()
