"""The benchmark must be fair, must not spend by accident, and must refuse claims it cannot support."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.bench import __main__ as bench, drivers, stats, world
from tools.bench.tasks import PAGES, TASKS


class TestBench(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        self.base = Path(hold.name)

    def go(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = bench.main(list(args))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()+err.getvalue()

    def test_every_hidden_test_can_fail_and_pass(self):
        self.assertEqual(bench.check(), [])

    def test_arms_differ_only_in_where_the_documents_are(self):
        read = lambda work: {p.relative_to(work).as_posix(): p.read_text() for p in work.rglob("*") if p.is_file() and ".git" not in p.parts}
        work = {arm: read(world.build(tempfile.mkdtemp(dir=self.base), arm)) for arm in world.ARMS}
        for arm, files in work.items():
            code = {k: v for k, v in files.items() if not k.startswith("docs/") and k not in ("CLAUDE.md", "AGENTS.md")}
            self.assertEqual(code, work["blind"], arm)
        self.assertEqual({k[5:]: v for k, v in work["docs"].items() if k.startswith("docs/")}, PAGES)
        self.assertEqual(work["agentnet"], work["blind"])
        for arm in world.ARMS:
            self.assertNotIn("TestHidden", json.dumps(work[arm]))

    def test_a_free_run_reports_but_supports_no_claim(self):
        out = str(self.base/"study")
        code, said = self.go("run", out, "--tasks", "warn-earlier", "any-case", "--arms", "docs", "agentnet")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.go("run", out, "--tasks", "warn-earlier", "any-case", "--arms", "docs", "agentnet")[1].count("accepted"), 0)
        self.assertIn("another plan", self.go("run", out, "--tasks", "warn-earlier", "--arms", "docs", "agentnet")[0])
        found = bench.report(self.base/"study", draws=200)
        self.assertTrue(found["complete"])
        self.assertFalse(found["lower_cost"]["allowed"])
        self.assertIn("without a model", found["lower_cost"]["because"][0])

    def test_money_needs_every_switch(self):
        with patch.object(drivers.subprocess, "run", side_effect=AssertionError("started")):
            for args in (["--client", "claude"], ["--client", "claude", "--model", "m", "--budget-usd", "5"], ["--client", "claude", "--model", "m", "--budget-usd", "5", "--confirm-spend", "--key-env", "NO_SUCH_KEY"]):
                self.assertEqual(self.go("run", str(self.base/"x"), *args)[0], 2)
            with patch.dict("os.environ", {"BENCH_KEY": "k"}):
                code, said = self.go("run", str(self.base/"x"), "--client", "claude", "--model", "m", "--budget-usd", "5", "--confirm-spend", "--key-env", "BENCH_KEY")
        self.assertEqual(code, 2)
        self.assertIn("container", said)

    def test_the_claim_needs_every_condition(self):
        tasks = [f"t{i}" for i in range(48)]

        def study(name, **change):
            folder = self.base/name
            folder.mkdir()
            plan = dict(client="claude", model="m", arms=["docs", "agentnet"], repeats=2, tasks=tasks, seed=1, cap=1)
            (folder/"plan.json").write_text(json.dumps(dict(lock="L", plan=plan)))
            rows = []
            for n, t in enumerate(tasks):
                for arm in plan["arms"]:
                    for repeat in (1, 2):
                        usd = 1. if arm == "docs" else change.get("neutral", .8) if n < 12 else change.get("cost", .7)+(n % 5)*.02
                        rows.append(dict(lock="L", task=t, family="neutral" if n < 12 else "rule", arm=arm, repeat=repeat, synthetic=False, calls=1, usd=usd if not change.get("unpriced") else None,
                                         accepted=arm == "docs" or n >= change.get("lost", 0)))
            (folder/"runs.jsonl").write_text("\n".join(map(json.dumps, rows[:len(rows)-change.get("missing", 0)]))+"\n")
            return bench.report(folder, draws=300)["lower_cost"]
        self.assertTrue(study("good")["allowed"])
        for name, change, words in (("dear", dict(cost=1.1), "reaches 1"), ("missing", dict(missing=1), "not complete"), ("worse", dict(lost=12), "lower"),
                                    ("heavy", dict(neutral=1.3), "no document"), ("unpriced", dict(unpriced=True), "no cost")):
            with self.subTest(name):
                found = study(name, **change)
                self.assertFalse(found["allowed"])
                self.assertIn(words, " ".join(found["because"]))

    def test_usage_includes_helpers_and_survives_a_broken_stream(self):
        lines = [dict(type="assistant", message=dict(content=[dict(type="tool_use", name="mcp__agentnet__adaptive_context")])), "noise",
                 dict(type="result", subtype="success", num_turns=4, total_cost_usd=.12, usage=dict(input_tokens=1), modelUsage=dict(a=dict(inputTokens=10, outputTokens=5), b=dict(inputTokens=7, cacheReadInputTokens=3)))]
        found = drivers.read_claude("\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines), 0, 2)
        self.assertEqual((found["usage"]["input_uncached"], found["usage"]["cache_read"], found["usd"], found["calls"], found["stop"]), (17, 3, .12, 1, "done"))
        self.assertEqual(drivers.read_claude("{", None, 9)["stop"], "timeout")

    def test_failures_count_in_the_cost(self):
        tasks = [dict(a=[(1, 1), (1, 0)], b=[(1, 1), (1, 1)])]
        self.assertEqual((stats.rate(tasks[0]["a"]), stats.ratio(tasks, "a", "b")), (2, 2))


if __name__ == "__main__":
    unittest.main()
