import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools.trials import prepare, summarize, git


class TestTrials(TestCase):
    def test_pinned_pairs(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory) / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            (repo / "task.md").write_text("committed")
            git(repo, "add", ".")
            git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", "start")
            (repo / "task.md").write_text("local edit")
            out = repo.parent / "work"
            trial = prepare(repo, out, "change", "copilot", "test-model", 2)
            rows = trial["runs"]
            ledger = json.loads((out/"ledger.json").read_text())
            self.assertNotIn("task",ledger)
            self.assertEqual([r["arm"] for r in ledger["runs"]],[r["arm"] for r in rows])
            self.assertIsNone(ledger["runs"][1]["used"])
            self.assertEqual([r["arm"] for r in rows], ["native", "agentnet", "agentnet", "native"])
            with self.assertRaises(ValueError):
                summarize(trial)
            for i, r in enumerate(rows):
                root = out / r["checkout"]
                self.assertEqual((root / "task.md").read_text(), "committed")
                self.assertEqual(git(root, "remote"), "")
                r.update(seconds=30, accepted=i == 0, tool_calls=i, cost_usd=0.5)
            result = summarize(trial)
            self.assertEqual(result["native"]["usd_per_accepted"], 1)
            self.assertIsNone(result["agentnet"]["usd_per_accepted"])
            self.assertIsNone(result["native"]["median_input_tokens"])
            rows[-1]["tool_calls"] = -1
            with self.assertRaises(ValueError):
                summarize(trial)
