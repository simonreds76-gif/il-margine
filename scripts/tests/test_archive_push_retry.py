"""Every job that pushes to the private match archive must retry with a rebase (12 Dec 2026).

Several jobs now write to the same archive repository; a single plain push loses the race and fails."""
import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


class ArchivePushRetry(unittest.TestCase):
    def test_archive_pushes_pull_and_retry(self):
        bad = []
        for wf in sorted(WORKFLOWS.glob("*.yml")):
            text = wf.read_text("utf-8")
            if "il-margine-match-archive" not in text:
                continue
            for line in text.splitlines():
                if re.search(r"\bgit push\b", line) and "pull --quiet --rebase" not in line and "HEAD:refs/heads/" not in line:
                    bad.append(f"{wf.name}: {line.strip()}")
        self.assertEqual(bad, [], "plain pushes to the shared archive")


if __name__ == "__main__":
    unittest.main()
