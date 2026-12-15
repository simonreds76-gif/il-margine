"""The public tennis tools need only OnCourt. A pricing failure must not stop them.

On 13 and 14 Dec 2026 the morning fair-odds step failed (timeout, dropped
connection) and the run exited before the Return Atlas post-step, so Return
Atlas, Matchday, Matchup Lab and the Challenger Atlas went unpublished for two days.
"""
import unittest
from pathlib import Path

PS = (Path(__file__).resolve().parents[1] / 'oncourt-am-refresh.ps1').read_text(encoding='utf-8')


class PublicToolsAfterPricingFailure(unittest.TestCase):
    def test_atlas_post_step_is_one_shared_function(self):
        self.assertEqual(PS.count('function Invoke-ReturnAtlasPostStep'), 1)
        self.assertEqual(PS.count('refresh-return-atlas.py'), 1)
        self.assertIn('$script:atlasAttempted = $true', PS)

    def test_normal_path_still_publishes_after_the_evidence_snapshot(self):
        snapshot = PS.index('=== Step 8c.2/8: Compact tennis evidence snapshot ===')
        call = PS.index('    Invoke-ReturnAtlasPostStep', snapshot)
        self.assertLess(call, PS.index('AM Tennis Refresh finished at'))

    def test_import_success_is_recorded_before_pricing(self):
        flag = PS.index('$oncourtImported = $true')
        self.assertLess(flag, PS.index('=== Step 3/8: Pinnacle odds + fair odds ==='))
        self.assertGreater(flag, PS.index('Supabase sync failed'))
        self.assertIn('$oncourtImported = $false', PS)

    def test_cleanup_publishes_after_a_scheduled_pricing_failure(self):
        cleanup = PS[PS.index('\nfinally {'):]
        block = cleanup[cleanup.index('if (-not $OnDemand -and $runStatusFinal -ne "ok" -and $oncourtImported)'):]
        block = block[:block.index('tennis-health-check.ps1')]
        self.assertIn('tennis-evidence-snapshot.py', block)
        self.assertIn('Invoke-ReturnAtlasPostStep', block)
        self.assertIn('-not $atlasAttempted', block)
        self.assertIn('-not $privateSnapshotAttempted', block)
        self.assertIn('catch', block)  # a publish problem never hides the pricing failure

    def test_the_original_failure_is_kept(self):
        fn = PS[PS.index('function Invoke-ReturnAtlasPostStep'):]
        fn = fn[:fn.index('\n}\n')]
        self.assertIn('if ([string]::IsNullOrWhiteSpace($script:runStatusErrorType))', fn)

    def test_pc_runtime_lines_are_kept(self):
        self.assertIn('--owner-pid $PID', PS)
        self.assertIn('Tennis props: off-season: nothing to refresh.', PS)


if __name__ == '__main__':
    unittest.main()
