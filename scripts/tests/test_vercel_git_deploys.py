import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class VercelGitDeploys(unittest.TestCase):
    def test_pushes_never_start_vercel_builds(self):
        # Every live and preview deploy is made on purpose from the deploy tools.
        # A pushed branch must not start a paid build by itself.
        config = json.loads((ROOT / "vercel.json").read_text())
        self.assertIs(config["git"]["deploymentEnabled"], False)


if __name__ == "__main__":
    unittest.main()
