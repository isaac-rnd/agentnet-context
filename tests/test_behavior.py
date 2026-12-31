from copy import deepcopy
import json
import subprocess
import sys

from agentnet.behavior import classify, evaluate, read_json, review, validate
from agentnet.engine import Engine
from agentnet.store import sync
from tests.test_engine import Fixture
from tools.demo_behavior import example, SHOP, RETURNS, COLLECT


class Behavior(Fixture):
    def setUp(self):
        super().setUp()
        self.ticket = "RET-42"
        self.scope = {"product":"shop"}
        self.path = self.root/"business.json"
        self.cfg = read_json(self.path)
        self.engine = Engine(self.path)
        self.base, self.patch = self.root/"base.json", self.root/"patch.json"
        sync(self.path)

    def plan(self, *args):
        return evaluate(self.path,self.ticket,self.scope,*args)

    def brief_cases(self, **kwargs):
        kwargs.setdefault("budget",4000)
        return json.loads(self.engine.query("examples",self.ticket,scope=self.scope,**kwargs))

    def observe(self, file, *args):
        plan = self.plan(*args)
        result = subprocess.check_output([sys.executable,"-B","-c",RETURNS+COLLECT],cwd=self.root/"shop",
                                         input=json.dumps(plan["inputs"]),text=True,timeout=10)
        plan["results"]=json.loads(result)
        file.write_text(json.dumps(plan))
        return plan

    def correct(self):
        self.observe(self.base)
        (self.root/"shop/returns.py").write_text(SHOP)
        sync(self.path)
        return self.observe(self.patch,self.base)

    def test_cache_after_format_change(self):
        from contextlib import closing
        import time
        from agentnet.features import digest
        from agentnet.store import connect,state
        day="2026-12-31"
        with closing(connect(self.path)) as db:
            old=digest([state(db)["snapshot"],None,None,"examples",self.ticket,self.scope,"graph",4000,day])
            db.execute("INSERT INTO cache VALUES(?,?,?,?)",(old,'{"examples":[]}',time.time()+300,time.time()))
        brief=self.brief_cases(as_of=day)
        self.assertIn("example_columns",brief)
        self.assertEqual(self.engine.last_cache,"miss")
        self.assertEqual(self.brief_cases(as_of=day),brief)
        self.assertEqual(self.engine.last_cache,"memory")
        self.engine=Engine(self.path)
        self.assertEqual(self.brief_cases(as_of=day),brief)
        self.assertEqual(self.engine.last_cache,"disk")

    def test_one_call_equivalence(self):
        from tools.eval_brief import measure
        result=measure()
        self.assertEqual(result["verified_examples"],9)
        self.assertLess(result["brief_with_examples"]["local_units"],
                        result["brief_and_two_inspections"]["local_units"])

    def test_unresolved_and_mixed_schema(self):
        file=self.root/"mixed.json"
        table=read_json(self.root/"cases/returns.json")
        table["cases"][0]["expected"]=None
        table["cases"][1]["input"]["optional"]=True
        file.write_text(json.dumps(table))
        output=self.root/"mixed-reviewed.json"
        review(self.path,file,output)
        sync(output)
        brief=json.loads(Engine(output).query("examples",self.ticket,scope=self.scope,budget=4000))
        self.assertEqual(brief["status"],"clarify")
        self.assertNotIn("example_columns",brief)
        self.assertEqual(brief["examples"][0]["intent"],"unresolved")

    def test_six_faults(self):
        self.observe(self.base)
        changes = {"south":("region == 'north' and ",""),"nonmember":("member and ",""),
                   "off":(" and pilot",""),"inclusive":("30 if","29 if"),
                   "final":("not final_sale and ",""),"negative":("0 <= days","days")}
        for key,(old,new) in changes.items():
            with self.subTest(fault=key):
                (self.root/"shop/returns.py").write_text(SHOP.replace(old,new))
                sync(self.path)
                self.observe(self.patch,self.base)
                report=self.plan(self.base,self.patch)
                self.assertEqual(report["status"],"fail")
                self.assertEqual(report["cases"][0]["id"],key)
                self.assertEqual(report["cases"][0]["outcome"],
                                 "missed_change" if key=="inclusive" else "unexpected_change")

    def test_alternative_implementation(self):
        self.correct()
        self.assertEqual(self.plan(self.base,self.patch)["status"],"pass")
        (self.root/"shop/returns.py").write_text("""def return_allowed(days, region, member, final_sale, pilot):
    if days < 0 or final_sale:
        return False
    if days <= 14:
        return True
    return days < 31 and (region, member, pilot) == ('north', True, True)
""")
        sync(self.path)
        self.assertEqual(self.plan(self.base,self.patch)["status"],"unknown")
        self.observe(self.patch,self.base)
        self.assertEqual(self.plan(self.base,self.patch)["status"],"pass")

    def test_unknowns(self):
        valid = self.correct()
        for key in ("runner","base","head","scope","review","ticket","inputs","snapshot","as_of"):
            self.patch.write_text(json.dumps(dict(valid,**{key:"other"})))
            self.assertEqual(self.plan(self.base,self.patch)["status"],"unknown")
        for status in ("skipped","flaky","timeout","error",None):
            row = deepcopy(valid)
            if status:
                row["results"]["south"]["status"]=status
            else:
                del row["results"]["south"]
            self.patch.write_text(json.dumps(row))
            data = self.plan(self.base,self.patch)
            self.assertEqual(data["status"],"unknown")
            self.assertEqual(data["cases"][0]["id"],"south")
        self.patch.write_text(json.dumps(valid))
        self.base.write_text(json.dumps(dict(read_json(self.base),results={})))
        self.assertEqual(self.plan(self.base,self.patch)["status"],"unknown")

    def test_review(self):
        dest = self.root/"new.json"
        draft = self.root/"cases/returns.json"
        original = self.root/"agentnet.json"
        before = original.read_bytes()
        review(original,draft,dest)
        self.assertEqual(before,original.read_bytes())
        self.assertEqual(read_json(dest),self.cfg)
        with self.assertRaises(FileExistsError):
            review(original,draft,dest)
        self.cfg["tables"][0]["cases"][0]["expected"]=True
        self.refresh()
        self.assertEqual(self.brief_cases()["status"],"clarify")
        with self.assertRaises(ValueError):
            self.plan()

    def test_brief_budgets(self):
        brief=self.brief_cases()
        self.assertEqual(len(brief["examples"]),9)
        self.assertEqual([row["kind"] for row in brief["evidence"]],["symbol","test"])
        self.assertIn("test_standard",brief["evidence"][1]["excerpt"])
        self.assertEqual(self.brief_cases(budget=350)["status"],"incomplete")
        self.assertEqual(self.brief_cases(as_of="2035-01-01")["status"],"clarify")
        self.assertNotIn("examples",self.brief())
        self.scope={}
        self.assertEqual(self.brief_cases()["status"],"clarify")
        with self.assertRaises(ValueError):
            self.plan()

    def test_reapproval(self):
        self.brief_cases()
        (self.root/"records/policy.md").write_text("Rule changed")
        with self.assertRaises(ValueError):
            self.plan()
        updates=sync(self.path)
        self.assertEqual(self.brief_cases()["status"],"clarify")
        self.cfg["rules"][0]["sha256"]=updates["records"]["src/POL-9"]
        self.refresh()
        self.assertEqual(self.brief_cases()["status"],"clarify")
        with self.assertRaises(ValueError):
            self.plan()

    def test_cases(self):
        self.base.write_text('{"x":0,"x":1}')
        with self.assertRaises(ValueError):
            read_json(self.base)
        row = self.cfg["tables"][0]["cases"][0]
        for bad in ([],[row,row],[row,dict(row,id="dup")],[dict(row,input={})],[dict(row,expected={})]):
            with self.assertRaises(ValueError):
                validate(bad)
        self.assertEqual(classify(row,False,0),"unexpected_change")
        self.assertEqual(classify(row,True,True),"existing_violation")
        self.assertEqual(classify(dict(row,expected=None),False,False),"unknown")

    def test_shipping(self):
        result = example(self.root/"trial",True)
        self.assertEqual(result["first_failure"]["id"],"duplicate")
        self.assertEqual(result["fixed"]["intended_change"],2)
