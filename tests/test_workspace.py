from contextlib import closing
import json

from agentnet.memory import edit, validate
from agentnet.relevance import analyze
from agentnet.store import connect, sync
from tests.test_engine import Fixture


class Workspace(Fixture):
    def test_explain(self):
        rows = json.loads(self.engine.query("explore", "RET-42", budget=5000))["evidence"]
        self.assertEqual(rows[0]["id"],"src/RET-42")
        self.assertAlmostEqual(sum(row["score"] for row in rows),1,places=6)
        test = next(row for row in rows if row["kind"]=="test")
        self.assertEqual(test["hops"],3)
        self.assertEqual(len(test["via"]),3)

    def test_clusters(self):
        with closing(connect(self.path)) as db:
            db.executemany("INSERT INTO edge VALUES(?,?,?)",[
                ("a","possible_call","b"), ("b","part_of","c"), ("c","possible_call","d")])
            rows,edges = analyze(db,{"a":1})
            self.assertEqual(len(edges),3)
            groups = {r["id"]:r["community"] for r in rows}
            self.assertEqual(groups["a"],groups["b"])
            self.assertEqual(groups["c"],groups["d"])
            self.assertNotEqual(groups["a"],groups["c"])
            self.assertEqual(analyze(db,{"isolated":1})[0][0]["score"],1)
            self.assertEqual(len(analyze(db,{"a":1},limit=2)[0]),2)

    def notes(self):
        return json.loads(self.engine.query("recall","RET-42"))["evidence"]

    def test_notes(self):
        with self.assertRaises(ValueError):
            edit(self.path,"RET-42","private")
        self.cfg["handovers"]=True
        self.refresh()
        edit(self.path,"RET-42","Check midnight rounding","lesson")
        self.assertFalse(self.notes()[0]["stale"])
        self.assertNotIn("rounding",str(self.brief()))
        self.assertEqual(self.notes()[0]["kind"],"lesson")
        (self.root/"shop/returns.py").write_text("# modified")
        sync(self.path)
        self.assertTrue(self.notes()[0]["stale"])
        edit(self.path,"RET-42")
        self.assertEqual(self.notes(),[])
        edit(self.path,"RET-42","New")
        self.assertEqual(self.notes()[0]["text"],"New")
        self.cfg["sources"].pop()
        self.refresh()
        self.assertEqual(self.notes(),[])

    def test_guardrails(self):
        for cfg in ({"access_file":"x"},{"sources":[{"provider":"github"}]}):
            with self.assertRaises(ValueError):
                validate(dict(cfg,handovers=True))
        self.cfg["handovers"]=True
        self.refresh()
        for text in ["", "password="+"x"*10, "a"*1201]:
            with self.assertRaises(ValueError):
                edit(self.path,"RET-42",text)
        for i in range(22):
            edit(self.path,"RET-42",str(i))
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM memory").fetchone()[0],20)
