from contextlib import closing
import json
import time
from unittest.mock import patch

from agentnet.engine import Engine
from agentnet.features import count
from agentnet.routing import deliver
from agentnet.store import connect, sync
from tests.test_engine import Fixture


class Routing(Fixture):
    def use(self,name):
        self.path=self.root/(name+".json")
        self.cfg=json.loads(self.path.read_text())
        sync(self.path)
        self.engine=Engine(self.path)

    def route(self,q="RET-42",since=None,scope=None,budget=4000):
        result=deliver(self.engine,q,{"product":"shop"} if scope is None else scope,budget,since)
        self.assertLessEqual(count(result,{}),budget)
        return json.loads(result)

    def test_reconstructed_chain(self):
        from tools.eval_routing import replay
        runs=replay()["followups"]
        self.assertTrue(all(t["delta"]<t["full"] for t in runs))
        self.assertEqual([t["evidence_sent"] for t in runs],[0,1,0])

    def test_lookup_paths(self):
        with patch("agentnet.engine.nearest",side_effect=AssertionError):
            direct=self.route("return_allowed")
            self.assertEqual(direct["route"],"exact")
            self.assertIn("return_allowed",direct["evidence"][0]["id"])
            self.assertEqual(self.route("repo/returns.py:1#return_allowed")["route"],"exact")
            self.assertEqual(self.route("who calls return_allowed?")["route"],"impact")
            self.assertEqual(self.route("returns for pilot")["route"],"lexical")
        self.assertEqual(self.route("impact of billing changes")["route"],"graph")
        self.use("semantic")
        self.assertEqual(self.route("parcel delay")["route"],"flat")

    def test_conflict_and_scope(self):
        self.assertEqual(self.route(scope={})["clarification"]["field"],"product")
        self.use("conflict")
        conflict=self.route("Implement OPS-12 please")["clarification"]
        self.assertIn("45 minutes",conflict["question"])
        self.assertIn("60 minutes",conflict["question"])
        self.assertEqual({x["source"] for x in conflict["sources"]},{"src/SLA-3","src/OLD-1"})
        (self.root/"records/event-legacy.md").write_text("Unreviewed words")
        sync(self.path)
        result=self.route("OPS-12")
        self.assertNotIn("Unreviewed words",str(result))
        self.assertEqual(result["status"],"clarify")
        self.assertNotIn("receipt",result)

    def test_multiple(self):
        self.cfg["sources"][-1]["kind"]="ticket"
        self.refresh()
        res=self.route("Compare RET-42 and CHAT-71")
        self.assertEqual(res["clarification"]["reason"],"several_tickets")

    def test_followup(self):
        self.use("business")
        initial=self.route()
        repeat=self.route(since=initial["receipt"])
        self.assertTrue(repeat["repeated"])
        self.assertTrue(repeat["reuse_examples"])
        self.assertEqual(repeat["rules"],initial["rules"])
        self.assertEqual(repeat["evidence"],[])
        path=self.root/"shop/returns.py"
        path.write_text(path.read_text().replace("14","15"))
        with self.assertRaises(ValueError):
            self.route(since=repeat["receipt"])
        sync(self.path)
        delta=self.route(since=repeat["receipt"])
        self.assertNotIn("repeated",delta)
        self.assertEqual(delta["positions"],[0])
        self.assertEqual(delta["reuse"],[[1,1]])
        self.assertIn("15",delta["evidence"][0]["excerpt"])
        self.assertEqual(delta["delivery"],"delta")
        self.assertEqual(self.route()["delivery"],"full")

    def test_expiry_and_scope_reset(self):
        first=self.route()
        handle=first["receipt"]
        for args in [dict(q="who calls return_allowed"),dict(scope={"product":"shop","team":"B"}),dict(budget=3500)]:
            self.assertEqual(self.route(since=handle,**args)["delivery"],"full")
        with closing(connect(self.path)) as db:
            value=db.execute("SELECT data FROM receipts WHERE id=?",(handle,)).fetchone()[0]
            self.assertNotIn("return_allowed",value)
            db.execute("UPDATE receipts SET expires=0")
        self.assertEqual(self.route(since=handle)["delivery"],"full")
        with self.assertRaises(ValueError):
            self.route(since="invalid")

    def test_revoked_grant(self):
        grant=self.root/"grant.json"
        payload={"principal":"reader","expires":int(time.time())+3600,
                 "sources":[x["id"] for x in self.cfg["sources"]]}
        grant.write_text(json.dumps(payload))
        self.cfg.update(access_file=grant.name,principal="reader")
        self.refresh()
        first=self.route()
        sync(self.path)
        self.assertEqual(self.route(since=first["receipt"])["delivery"],"full")
        grant.write_text(json.dumps(dict(payload,sources=[])))
        with self.assertRaises(ValueError):
            self.route(since=first["receipt"])

    def test_removal_and_budget(self):
        self.use("business")
        self.assertEqual(self.route(budget=400)["status"],"incomplete")
        initial=self.route()
        (self.root/"shop/test_returns.py").unlink()
        sync(self.path)
        delta=self.route(since=initial["receipt"])
        self.assertEqual(delta["dropped"],[1])
        self.assertNotIn("test_standard",str(delta))
