from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
import io
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless

from agentnet.behavior import read_json,review
from agentnet.cli import main
from agentnet.engine import Engine
from agentnet.features import canonical,count
from agentnet.focus import factor
from agentnet.mutation import audit,challenge
from agentnet.preflight import preflight
from agentnet.scan import git
from agentnet.session import Replay
from agentnet.store import config,sync
from agentnet.typed import typed
from tools.check_predicates import CASES,predicate
from tools.demo_preflight import prepare
from tools.demo_verification import experiment,GRID


class Verification(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/"demo"
        self.path=prepare(self.folder)
        self.table=read_json(self.path)["tables"][0]

    def focus(self,**kw):
        return json.loads(Engine(self.path).query("focus","RET-42",scope={"product":"shop"},**kw))

    def test_factor_roundtrip(self):
        for cases in (self.table["cases"],self.table["cases"][::3],
                      [dict(input=dict(x=v),before=True,expected=False) for v in [True,1,1.0,"1"]]):
            pack=factor(cases)
            result=[]
            for row in pack["products"]:
                for values in product(*row[:-2]):
                    args=dict(zip(pack["columns"],values))
                    result.append(canonical([args,*row[-2:]]))
            self.assertEqual(sorted(result),sorted(canonical([r["input"],r["before"],r["expected"]]) for r in cases))

    def test_focus_and_evidence(self):
        response=self.focus(budget=2000)
        self.assertEqual(response["case_count"],112)
        self.assertEqual(len(response["decisions"]["products"]),7)
        self.assertEqual([x["kind"] for x in response["evidence"]],["symbol","test"])
        self.assertEqual(response["rules"]["return_window"]["rule"],(self.folder/"records/policy.md").read_text())
        self.assertLessEqual(count(canonical(response),config(self.path)),2000)
        self.assertEqual(self.focus(budget=300)["status"],"incomplete")
        self.assertEqual(json.loads(Engine(self.path).query("focus","RET-42"))["status"],"clarify")
        policy=self.folder/"records/policy.md"
        policy.write_text("Policy changed")
        sync(self.path)
        self.assertEqual(self.focus()["status"],"clarify")
        with self.assertRaises(ValueError):
            audit(self.path,GRID)

    def test_hook_opt_in(self):
        from agentnet.onboard import hook,integrate
        event=dict(hook_event_name="UserPromptSubmit",cwd=str(self.folder/"shop"),prompt="RET-42")
        scope={"product":"shop"}
        self.assertNotIn("products",str(hook(self.path,event,scope)))
        self.assertIn("products",str(hook(self.path,event,scope,True)))
        out=self.folder/"integration"
        integrate(self.path,out,scope,True)
        self.assertIn("--focus",(out/"claude-settings.json").read_text())

    def test_experiment(self):
        data=experiment(self.folder/"other")
        self.assertLess(data["focus"],data["expanded"])
        partial,full=data["runs"]
        self.assertEqual((partial["detected"],full["detected"]),(20,22))
        self.assertEqual(len(full["suite"]),10)
        self.assertEqual(full["status"],"inconclusive")
        self.assertEqual({s["suggestion"]["input"]["days"] for s in partial["survivors"] if "suggestion" in s},{30})

    def test_wrong_expression_or_undecided(self):
        with self.assertRaises(ValueError):
            challenge(self.table,dict(read_json(GRID),expected="False"))
        self.table["cases"][0]["expected"]=None
        with self.assertRaises(ValueError):
            challenge(self.table,read_json(GRID))

    @skipUnless(find_spec("tree_sitter_java") and find_spec("tree_sitter_typescript"),"requires syntax extra")
    def test_typed_staging(self):
        root=self.folder/"shop"
        for java,name in ((True,"Returns.java"),(False,"returns.ts")):
            with self.subTest(name=name):
                file=root/name
                file.write_text(predicate(java,window="14"))
                git(root,"add",name)
                git(root,"-c","user.email=test@example.org","-c","user.name=Example","commit","-qm","baseline")
                draft=read_json(self.folder/"grid.json")
                for row,args in zip(draft["cases"],CASES):
                    row.update(input=args,before=not args["finalSale"] and 0<=args["days"]<=14,
                               expected=not args["finalSale"] and 0<=args["days"]<=(30 if args["north"] and
                                        args["member"] and args["pilot"] else 14))
                spec=self.folder/"typed.json"
                spec.write_text(canonical(draft))
                path=self.folder/(name+".json")
                initial=self.folder/"agentnet.json"
                sync(initial)
                review(initial,spec,path,name+"#allowed")
                for candidate,status in [(predicate(java,condition="member && pilot"),"fail"),
                                        (predicate(java),"pass"),(predicate(java,condition="run()"),"unknown")]:
                    file.write_text(candidate)
                    git(root,"add",name)
                    sync(path)
                    result=preflight(path)
                    self.assertEqual(result["status"],status,result)
                    if status=="fail":
                        self.assertIn("allowed(",result["reports"][0]["regression"])
                        out=self.folder/(name+".vectors.json")
                        preflight(path,vectors=out)
                        self.assertEqual(len(read_json(out)["targets"][0]["cases"]),112)
                        with self.assertRaises(ValueError):
                            preflight(path,test_file=self.folder/"bad.py")
                git(root,"restore","--staged","--worktree","--source=HEAD",name)

    @skipUnless(find_spec("tree_sitter_java") and find_spec("tree_sitter_typescript"),"requires syntax extra")
    def test_typed_rejects_unsupported(self):
        for java,name in ((True,"Returns.java"),(False,"returns.ts")):
            for condition in ["evil()", "north && 1","days > 2147483648","north || unknown","obj.member"]:
                with self.assertRaises(ValueError):
                    typed(predicate(java,condition=condition).encode(),"allowed",name)
            _,run=typed(predicate(java).encode(),"allowed",name)
            for days in (True,2**31,"5",1.2):
                with self.assertRaises(ValueError):
                    run(dict(CASES[0],days=days))


def stream(events):
    return io.BytesIO("\n".join(map(canonical,events)).encode())


class Sessions(TestCase):
    def setUp(self):
        self.codex=[dict(type="thread.started",thread_id="hidden"),dict(type="turn.started")]
        for i,kind in enumerate(["mcp_tool_call","mcp_tool_call","file_change","mcp_tool_call"]):
            self.codex.append(dict(type="item.completed",item=dict(id=str(i),type=kind,status="completed",
                                server="agentnet",tool="find_context",arguments=dict(query="hidden"))))
        self.codex.append(dict(type="turn.completed",usage=dict(input_tokens=90,cached_input_tokens=25,output_tokens=20)))

    def test_replay(self):
        log=Replay("codex").ingest(stream(self.codex)).result()
        self.assertEqual(log["repeat_candidates"],1)
        self.assertEqual(log["tool_calls"],4)
        self.assertEqual(log["timeline"][1]["repeat_of"],1)
        self.assertIsNone(log["usage"]["reasoning_output_tokens"])
        self.assertIsNone(log["billed_usd"])
        self.assertNotIn("hidden",str(log))

    def test_malformed(self):
        for rows in (self.codex[:-1],self.codex*2,self.codex+[self.codex[-1]],
                     self.codex[:3]+self.codex[2:],self.codex[:-1]+[dict(type="turn.failed")],
                     self.codex[:-1]+[dict(type="turn.completed",usage=dict(input_tokens=-2,output_tokens=1))]):
            with self.assertRaises(ValueError):
                Replay("codex").ingest(stream(rows))

    def test_claude(self):
        events=[dict(type="system",subtype="init",session_id="hidden")]
        for i in range(2):
            events.append(dict(type="assistant",message=dict(content=[dict(type="tool_use",id=str(i),
                          name="mcp__agentnet__route_context",input=dict(query="hidden"))])))
        events.append(dict(type="result",subtype="success",usage=dict(input_tokens=34,output_tokens=22),
                           total_cost_usd=0.06,result="hidden"))
        with TemporaryDirectory() as folder:
            f=Path(folder)/"events.jsonl"
            f.write_bytes(stream(events).getvalue())
            out,err=io.StringIO(),io.StringIO()
            with redirect_stdout(out),redirect_stderr(err):
                self.assertEqual(main(["replay-session",str(f),"--client","claude-code","--live"]),0)
            result=json.loads(out.getvalue())
            self.assertEqual(result["estimated_api_usd"],"0.06")
            self.assertEqual(result["repeat_candidates"],1)
            self.assertNotIn("hidden",out.getvalue()+err.getvalue())
            self.assertEqual(len(err.getvalue().splitlines()),3)
