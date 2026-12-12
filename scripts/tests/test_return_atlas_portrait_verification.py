import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "refresh-return-atlas.py"
spec = importlib.util.spec_from_file_location("atlas_portrait_verification", SCRIPT)
atlas = importlib.util.module_from_spec(spec)
spec.loader.exec_module(atlas)

CHECKOUT = Path(".")
URL = "https://candidate.example.vercel.app"
PORTRAITS = [{"name": "Test Player", "src": "/photo.jpg"}]


class CandidatePortraitTests(unittest.TestCase):
    def test_timeout_retries_the_same_protected_candidate_with_bounded_curl(self):
        with patch.object(atlas, "run", side_effect=[
            subprocess.TimeoutExpired("vercel", 35), json.dumps(PORTRAITS),
        ]) as command, patch.object(atlas, "read_json", return_value=PORTRAITS) as read, \
                patch.object(atlas.time, "sleep"):
            atlas.verify_candidate_portraits(CHECKOUT, "vercel", URL)

        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args_list[0], command.call_args_list[1])
        args, cwd = command.call_args.args
        self.assertEqual(cwd, CHECKOUT)
        self.assertEqual(args[:6], ["vercel", "curl", "/tennis-matchup/portraits.json", "--deployment", URL, "--"])
        for option in ("--fail", "--show-error", "--connect-timeout", "--max-time", "--retry-max-time"):
            self.assertIn(option, args)
        self.assertLess(command.call_args.kwargs["timeout"] * 2, 90)
        read.assert_called_once_with(CHECKOUT / atlas.CATALOGUE)

    def test_persistent_cli_timeout_stops_before_accepting_candidate(self):
        with patch.object(atlas, "run", side_effect=subprocess.TimeoutExpired("vercel", 35)) as command, \
                patch.object(atlas.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "portraits verification timed out"):
                atlas.verify_candidate_portraits(CHECKOUT, "vercel", URL)
        self.assertEqual(command.call_count, 2)

    def test_auth_failure_and_invalid_content_do_not_retry_the_cli(self):
        for result, error in [
            (atlas.PublicationAuthRequired("sign-in required"), atlas.PublicationAuthRequired),
            ("<html>unexpected response</html>", ValueError),
            ("[]", RuntimeError),
        ]:
            with self.subTest(result=result), patch.object(atlas, "run", side_effect=[result]) as command, \
                    patch.object(atlas, "read_json", return_value=PORTRAITS):
                with self.assertRaises(error):
                    atlas.verify_candidate_portraits(CHECKOUT, "vercel", URL)
            command.assert_called_once()


if __name__ == "__main__":
    unittest.main()
