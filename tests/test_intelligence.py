import json
from contextlib import closing
from agentnet.anticipate import prefetch, feedback
from agentnet.engine import Engine
from agentnet.governance import drift, record
from agentnet.routing import deliver
from agentnet.store import sync, connect
from tests.test_engine import Fixture

TICKET="OPS-12"
KEY="repo/dispatch.py:1#signal_delay"


class Intelligence(Fixture):
    def setUp(self):
        super().setUp()
        self.path=self.root/"autonomous.json"
        self.cfg=json.loads(self.path.read_text())
        self.engine=Engine(self.path)
        self.meta=sync(self.path)

    def route(self,query=TICKET,scope=None):
        return json.loads(deliver(self.engine,query,scope))

    def test_warm_cache(self):
        result=self.route()
        for row in result["evidence"][:2]:
            self.engine.query("inspect",row["id"],snapshot=result["snapshot"],budget=3000)
            self.assertEqual(self.engine.last_cache,"memory")
        fresh=Engine(self.path)
        fresh.query("inspect",KEY,snapshot=result["snapshot"],budget=3000)
        self.assertEqual(fresh.last_cache,"disk")
        manual=prefetch(self.engine,"signal_delay",{},4000)
        self.assertEqual([x["operation"] for x in manual["prepared"]],["inspect","impact"])
        (self.root/"orders/dispatch.py").write_text("pass")
        with self.assertRaises(ValueError):
            fresh.query("inspect",KEY,snapshot=result["snapshot"],budget=3000)

    def test_no_speculation_on_conflict(self):
        path=self.root/"conflict.json"
        sync(path)
        self.assertEqual(prefetch(Engine(path),TICKET,{},4000)["prepared"],[])

    def test_votes(self):
        start=self.route()
        key=start["evidence"][1]["id"]
        feedback(self.path,start["receipt"],"session1",key,"accepted")
        result=self.route("Implement OPS-12")
        self.assertTrue(result["adaptive"])
        self.assertEqual(result["evidence"][0]["id"],key)
        self.assertEqual(start["rules"],result["rules"])
        self.assertNotIn("adaptive",self.route(scope={"tenant":"new"}))
        with self.assertRaises(ValueError):
            feedback(self.path,start["receipt"],"session1",KEY,"accepted")
        with self.assertRaises(ValueError):
            feedback(self.path,start["receipt"],"other","src/SLA-3","accepted")
        feedback(self.path,result["receipt"],"session2",key,"rejected")
        self.assertEqual(self.route()["evidence"][0]["id"],KEY)
        feedback(self.path)
        self.assertNotIn("adaptive",self.route())

    def test_feedback_binding(self):
        old=self.route()
        feedback(self.path,old["receipt"],"abc",KEY,"rejected")
        self.assertNotEqual(self.route()["evidence"][0]["id"],KEY)
        self.patch_code("minutes >= 45")
        self.assertNotIn("adaptive",self.route())
        with self.assertRaises(ValueError):
            feedback(self.path,old["receipt"],"abc2",KEY,"rejected")
        self.cfg["intelligence"]=False
        self.refresh()
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outcomes").fetchone()[0],0)

    def service(self):
        return json.loads(self.engine.query("services",KEY,budget=4000))

    def test_cross_repository(self):
        data=self.service()
        self.assertEqual(data["downstream"],["alerts","delivery"])
        self.assertEqual(data["evidence"][-1]["kind"],"test")
        self.assertEqual([e[1] for e in data["evidence"][-1]["path"]],
                         ["possible_event:orders.delay.v1","declared:pager-forward","possible_call"])
        self.cfg["service_links"][0]["send"]="other"
        self.refresh()
        data=self.service()
        self.assertEqual(data["downstream"],["alerts"])
        self.assertEqual(data["unresolved_links"],[0])

    def test_decision_lifecycle(self):
        note=self.route()["decision_context"][0]
        self.assertEqual(note["source"],"src/SLA-3")
        self.assertNotIn("decision_context",self.route(scope={"region":"North"}))
        self.cfg["decision_notes"][0]["until"]="2026-01-02"
        self.refresh()
        self.assertNotIn("decision_context",self.route())
        new=self.root/"recorded.json"
        record(self.path,TICKET,{},"alert_time","2034-01-01","Leave time for delivery.",new)
        sync(new)
        notes=json.loads(Engine(new).query("decisions",TICKET))["evidence"]
        self.assertEqual([n["rationale"] for n in notes],["Leave time for delivery."])
        (self.root/"records/event.md").write_text("Revised ticket")
        sync(new)
        self.assertEqual(json.loads(Engine(new).query("decisions",TICKET))["evidence"],[])
        with self.assertRaises(ValueError):
            record(new,TICKET,{},"alert_time","2036-01-01","new",self.root/"late.json")

    def patch_code(self,expr):
        p=self.root/"orders/dispatch.py"
        p.write_text("def signal_delay(bus, order, minutes):\n    if order.express and "+expr+":\n        pass\n")
        sync(self.path)

    def test_drift(self):
        self.assertEqual(self.route()["guard_check"],"drift")
        result=json.loads(drift(self.path,TICKET,{},4000))
        self.assertEqual(result["evidence"][0]["observed"],[">=",60])
        self.assertEqual(result["evidence"][0]["line"],2)
        for expr,status in [("minutes >= 45","match"),("minutes > 45","drift"),
                            ("not minutes >= 45","unknown"),("minutes >= LIMIT","unknown"),("minutes >= 45 and minutes < 80","unknown")]:
            self.patch_code(expr)
            self.assertEqual(self.route()["guard_check"],status)
        (self.root/"records/event-rule.md").write_text("New text")
        sync(self.path)
        self.assertNotIn("decision_context",self.route())
        self.assertEqual(json.loads(drift(self.path,TICKET,{},4000))["status"],"clarify")

    def test_dynamic_comparison(self):
        from tools.demo_behavior import example
        folder=self.root/"trial"
        example(folder)
        args=(folder/"business.json","RET-42",{"product":"shop"},4000)
        self.assertEqual(json.loads(drift(*args))["status"],"unknown")
        result=json.loads(drift(*args,folder/"base.json",folder/"candidate.json"))
        self.assertEqual(result["status"],"drift")
        self.assertEqual(result["evidence"][0]["case"],"south")
        other=json.loads(drift(*args,folder/"base.json",folder/"fixed.json"))
        self.assertEqual(other["status"],"unknown")
