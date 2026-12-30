import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools.trials import git, prepare
from tools.audit_trials import blind, read, report


class TestAudit(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        repo = Path(t.name) / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "limit.txt").write_text("60")
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", "start")
        trial = repo.parent / "study"
        runs = prepare(repo, trial, "Fix the threshold", "copilot", "fixture", 2)["runs"]
        for r in runs:
            (trial / r["checkout"] / "limit.txt").write_text("45")
        self.audit = blind(trial)
        self.g = self.audit / "review/grades.json"
        self.c = self.audit / "charges.json"
        grades, charges = read(self.g), read(self.c)
        self.assertNotIn("native", str(grades))
        self.assertNotIn("agentnet", str(grades))
        grades["reviewer"] = "reviewer"
        charges["operator"] = "operator"
        for r in grades["grades"]:
            r["accepted"] = True
        for c in charges["entries"]:
            c["charges"] = [{"receipt": c["checkout"], "usd": "0.75" if "native" in c["checkout"] else "1"}]
        self.g.write_text(json.dumps(grades))
        self.c.write_text(json.dumps(charges))

    def test_costs_include_rejects(self):
        self.assertEqual(report(self.audit)["savings_percent"], -33.33)
        grades = read(self.g)
        label = read(self.audit / "assignment.json")["runs"][0]["label"]
        next(r for r in grades["grades"] if r["label"] == label)["accepted"] = False
        self.g.write_text(json.dumps(grades))
        result = report(self.audit)
        self.assertEqual(result["native"]["accepted"], 1)
        self.assertEqual(result["savings_percent"], 33.33)
        self.assertEqual(result["both_accepted"], 1)

    def test_identical_reviewer(self):
        g = read(self.g)
        g["reviewer"] = " OPERATOR "
        self.g.write_text(json.dumps(g))
        with self.assertRaises(ValueError):
            report(self.audit)

    def test_duplicate_receipt(self):
        c = read(self.c)
        c["entries"][0]["charges"] = c["entries"][1]["charges"]
        self.c.write_text(json.dumps(c))
        with self.assertRaises(ValueError):
            report(self.audit)

    def test_zero_accepted(self):
        g = read(self.g)
        for r in g["grades"]:
            r["accepted"] = False
        self.g.write_text(json.dumps(g))
        self.assertIsNone(report(self.audit)["savings_percent"])

    def test_changed_patch(self):
        next((self.audit / "review").glob("*.patch")).write_text("edited")
        with self.assertRaises(ValueError):
            report(self.audit)
