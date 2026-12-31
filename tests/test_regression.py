from itertools import combinations
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from agentnet.pr import render
from agentnet.regression import cover,select
from tools.demo_regression import build
from tools.demo_behavior import example


class Selection(unittest.TestCase):
    def test_grid(self):
        with TemporaryDirectory() as folder:
            result=build(Path(folder)/"example")
            self.assertEqual(len(result),6)
            self.assertEqual({k for r in result for k in r["detects"]},
                             {"region","membership","switch","boundary","final","negative"})

    def test_exact_against_exhaustive(self):
        rng=random.Random(42)
        for _ in range(40):
            hits={str(i):{j for j in range(7) if rng.random()<0.4} for i in range(8)}
            required={"1"}
            all_hits=set().union(*hits.values())
            result,method=cover(hits,required)
            self.assertEqual(method,"exact")
            self.assertTrue(required<=set(result))
            self.assertEqual(set().union(*(hits[k] for k in result)),all_hits)
            for smaller in combinations(hits,len(result)-1):
                if required.issubset(smaller):
                    self.assertNotEqual(set().union(*(hits[k] for k in smaller)),all_hits)

    def test_greedy(self):
        hits={str(i):{i} for i in range(20)}
        hits["broad"]=set(range(19))
        self.assertEqual(cover(hits),(["19","broad"],"greedy"))
        with self.assertRaises(ValueError):
            cover(hits,["absent"])


class Reports(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name)/"returns"
        example(self.dir)
        self.args=(self.dir/"business.json","RET-42",{"product":"shop"},self.dir/"base.json")
        self.candidate=self.dir/"candidate.json"
        self.fixed=self.dir/"fixed.json"

    def test_setup_preview(self):
        from agentnet.setup_client import setup
        cfg=self.args[0]
        opts=dict(base=self.args[-1],candidate=self.candidate,reference=self.fixed)
        with self.assertRaises(ValueError):
            setup(cfg,"copilot",**opts)
        for client in ("claude","copilot"):
            out=setup(cfg,client,mutants=[self.candidate],**opts)
            entry=out["configuration"]["mcpServers"]["agentnet"]
            self.assertEqual(entry["args"][-2:],["--mutants",str(self.candidate.resolve())])
            if client=="copilot":
                self.assertTrue({"pr_summary","select_regressions"}<=set(entry["tools"]))

    def test_redaction_and_cost(self):
        ledger=Path(__file__).resolve().parents[1]/"examples/ledger-claude-code.json"
        status,text=render(*self.args,self.candidate,ledger,"pair-0")
        self.assertEqual(status,"fail")
        self.assertIn("Unexpected change | 1",text)
        self.assertIn("synthetic",text)
        self.assertIn("USD 0.70",text)
        for secret in ("shop","south","RET-42","POL-9","demo-1",str(self.dir)):
            self.assertNotIn(secret,text)
        self.assertIn("south",render(*self.args,self.candidate,private=True)[1])
        with self.assertRaises(ValueError):
            render(*self.args,self.candidate,ledger,"pair-99")

    def test_missing_is_never_green(self):
        status,text=render(*self.args,self.fixed)
        self.assertEqual(status,"unknown")
        self.assertNotIn("PASS",text)
        candidate=json.loads(self.candidate.read_text())
        del candidate["results"]["south"]
        self.candidate.write_text(json.dumps(candidate))
        self.assertEqual(render(*self.args,self.candidate)[0],"unknown")
        result=select(*self.args,self.fixed,[self.candidate])
        self.assertEqual(result["status"],"partial")
        self.assertEqual(len(result["incomplete_variants"]),1)
        self.assertFalse(result["selected"])

    def test_binding_and_no_detection(self):
        with self.assertRaises(ValueError):
            select(*self.args,self.fixed,[self.candidate,self.candidate])
        with self.assertRaises(ValueError):
            select(*self.args,self.candidate,[self.fixed])
        fixed=json.loads(self.fixed.read_text())
        candidate=json.loads(self.candidate.read_text())
        candidate["results"]=fixed["results"]
        self.candidate.write_text(json.dumps(candidate))
        result=select(*self.args,self.fixed,[self.candidate],["standard"])
        self.assertEqual(result["status"],"partial")
        self.assertEqual(result["selected"][0]["id"],"standard")
        self.assertEqual(len(result["survivors"]),1)
        candidate["runner"]="other"
        self.candidate.write_text(json.dumps(candidate))
        with self.assertRaises(ValueError):
            select(*self.args,self.fixed,[self.candidate])
