import json
from pathlib import Path
import unittest

from agentnet.scan import parse
from tools.compare_verified import summarize, unique


class Evaluation(unittest.TestCase):
    def test_test_classification(self):
        for file,expected in (("_pytest/fixtures.py","symbol"),("tests/foo.py","test"),
                              ("test_foo.py","test"),("contest/main.py","symbol")):
            self.assertEqual(next(parse(file,"def get_value(): pass"))[0],expected)

    def test_missing_and_extra(self):
        a,b = ["pytest-dev__pytest-"+i for i in ("1","2")]
        report = summarize([a,b],{"one":{a:True,b:False},"two":{b:True,"extra":True}})
        self.assertEqual(report["repositories"]["pytest-dev/pytest"]["resolved"],{"one":1,"two":1})
        self.assertEqual(report["missing"]["two"],1)
        self.assertEqual(report["pairs"][0]["only_b"],1)
        with self.assertRaises(ValueError):
            summarize([a,a],{})
        with self.assertRaises(ValueError):
            summarize([a],{"one":{a:"false"}})
        with self.assertRaises(ValueError):
            json.loads('{"a":true,"a":false}',object_pairs_hook=unique)

    def test_published_counts(self):
        docs = Path(__file__).resolve().parents[1]/"docs"
        report = json.loads((docs/"verified.json").read_text())
        totals = report["total"]
        for agent,score in totals["resolved"].items():
            self.assertEqual(score,sum(repo["resolved"][agent] for repo in report["repositories"].values()))
        for pair in report["pairs"]:
            self.assertEqual(sum(pair[k] for k in ("both","only_a","only_b","neither")),500)
            self.assertEqual(pair["only_a"]+pair["both"],totals["resolved"][pair["a"]])
        for result in json.loads((docs/"large.json").read_text()).values():
            for mode,hits in result["hits"].items():
                self.assertEqual(hits,sum(t["rank_at_10"][mode] is not None for t in result["tasks"]))
