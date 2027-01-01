from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch

from agentnet.access import manage
from agentnet.engine import Engine
from agentnet.features import count,canonical
from agentnet.onboard import onboard
from agentnet.planning import request
from agentnet.savings import summarize,export
from agentnet.setup_client import setup
from agentnet.store import config,connect,sync
from tools.demo_blueprint import build
from tools.demo_preflight import prepare


class Repository(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.path=build(self.folder)
        self.root=self.folder/"shop"

    def test_empty_config(self):
        with patch.object(Path,"home",return_value=self.folder):
            result=onboard(self.root)
            self.assertEqual(result["discovery"],dict(rule_examples=2,contracts=3))
        data=request(result["manifest"])
        self.assertEqual(data["status"],"provisional")
        self.assertEqual({r["source"] for r in data["candidate_rules"]},{"doc","change"})
        self.assertEqual({r["kind"] for r in data["contracts"]},{"event","http","table"})
        self.assertTrue(all(g["state"]=="candidate" for g in data["contracts"]))
        cfg=json.loads(self.path.read_text())
        cfg["history"]=0
        self.path.write_text(json.dumps(cfg))
        sync(self.path)
        self.assertEqual(len(request(self.path)["candidate_rules"]),1)

    def test_plan_and_repair(self):
        data=request(self.path,"refund_order",share=True)
        self.assertEqual(data["budget"]["complexity"],"distributed")
        self.assertEqual(data["contracts_found"],3)
        self.assertIn("repo/mail/worker.py",data["affected_files"])
        self.assertTrue(data["tests"][0].endswith("#test_refund"))
        self.assertEqual(request(self.path,handle=data["handoff"])["context"],data["context"])
        worker=self.root/"mail/worker.py"
        worker.write_text("\n"+worker.read_text())
        with self.assertRaises(ValueError):
            request(self.path,handle=data["handoff"])
        self.assertEqual(sync(self.path)["reconciliation"]["relocated"],1)
        with self.assertRaises(ValueError):
            request(self.path,handle=data["handoff"])
        worker.write_text("def register(): pass")
        self.assertEqual(sync(self.path)["reconciliation"]["retired"],1)
        self.assertNotIn("repo/mail/worker.py",request(self.path,"refund_order")["affected_files"])
        self.assertEqual(next(g for g in request(self.path)["contracts"] if g["kind"]=="event")["state"],"unpaired")

    def test_resync_minimal_local_manifest(self):
        self.path.write_text(json.dumps({"root":"shop"}))
        sync(self.path)
        plan=request(self.path,"refund_order",share=True)
        self.assertEqual(sync(self.path)["changed"],0)
        self.assertEqual(request(self.path,handle=plan["handoff"])["context"],plan["context"])

    def test_revoke_and_expire(self):
        secret=request(self.path,"refund_order",share=True)
        key=secret["handoff"]
        with patch("agentnet.planning.time.time",return_value=secret["expires"]+10):
            with self.assertRaises(ValueError):
                request(self.path,handle=key)
        manage(self.path,suspend=True)
        manage(self.path,resume=True)
        with self.assertRaises(ValueError):
            request(self.path,handle=key)
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM handoff").fetchone()[0],0)

    def test_budget(self):
        for maximum in (300,500,1000,3000):
            r=request(self.path,"refund_order",maximum=maximum,window=2400,reserve=1000)
            self.assertLessEqual(count(canonical(r),config(self.path)),min(maximum,1400))
        with self.assertRaises(ValueError):
            request(self.path,"refund_order",window=512,reserve=512)
        path=prepare(self.folder/"ticket")
        self.assertEqual(request(path,"RET-42",share=True)["status"],"clarify")
        scope={"product":"shop"}
        self.assertEqual(request(path,"RET-42",scope,maximum=500)["status"],"incomplete")
        ok=request(path,"RET-42",scope,share=True)
        self.assertEqual(ok["case_count"],112)
        self.assertEqual(ok["rules"]["return_window"]["id"],"src/POL-9")

    def test_route_checkout_path(self):
        sub=self.folder/"foreign"
        sub.mkdir()
        (sub/"billing.py").write_text("def foreign_refund(): return 2")
        cfg=json.loads(self.path.read_text())
        cfg.update(repositories={"secondary":"foreign"},allow_folder=True)
        self.path.write_text(json.dumps(cfg))
        sync(self.path)
        engine=Engine(self.path)
        def exact(q):
            return json.loads(engine.query("route",q,budget=4000))["evidence"][0]
        found=exact("refund_order")
        self.assertEqual(found["file"],"repo/store/order.py")
        self.assertEqual(found["checkout_path"],"store/order.py")
        self.assertIn(found["excerpt"],(self.root/found["checkout_path"]).read_text())
        other=exact("foreign_refund")
        self.assertEqual(other["file"],"repo@secondary/billing.py")
        self.assertNotIn("checkout_path",other)

    def test_long_exact_function(self):
        fn="def refund_order(order):\n"+("    # order accepted\n"*94)+"\n    return order"
        path=self.root/"store/order.py"
        path.write_text(fn)
        sync(self.path)
        engine=Engine(self.path)
        def route(size):
            return json.loads(engine.query("route","refund_order",budget=size))["evidence"][0]
        self.assertEqual(route(4000)["excerpt"],fn)
        self.assertTrue(route(4000)["complete_unit"])
        self.assertFalse(route(700)["complete_unit"])
        path.write_text("def refund_order(order): return 0")
        sync(self.path)
        self.assertEqual(route(4000)["excerpt"],path.read_text())

    def test_codex_setup(self):
        reply=setup(self.path,"codex")
        self.assertFalse(reply["settings_changed"])
        entry=tomllib.loads(reply["toml"])
        self.assertEqual(entry,reply["configuration"])
        self.assertIn("resume_plan",entry["mcp_servers"]["agentnet"]["enabled_tools"])

    def test_client_fixture(self):
        from tools.check_clients import check
        from types import SimpleNamespace
        import subprocess
        import shutil
        run,which=subprocess.run,shutil.which
        def fake(args,*a,**kw):
            if args[0] not in ("claude","copilot"):
                return run(args,*a,**kw)
            config=Path(args[args.index("--mcp-config")+1] if args[0]=="claude"
                        else next(x.split("@",1)[1] for x in args if x.startswith("--additional-mcp-config=")))
            cmd=json.loads(config.read_text())["mcpServers"]["agentnet"]["args"]
            case=json.loads(Path(cmd[cmd.index("-c")+1]).read_text())["tables"][0]["cases"][0]["id"]
            self.assertNotIn(case,str(args))
            return SimpleNamespace(returncode=0,stdout=("fail "+case+" region").encode())
        with patch("subprocess.run",side_effect=fake),patch("shutil.which",side_effect=lambda n,*a,**kw:n if n in ("claude","copilot") else which(n,*a,**kw)):
            with patch("tools.check_clients.setup",side_effect=lambda *a,**kw:dict(setup(*a,**kw),mcp_extra_detected=True)):
                for client in ("claude","copilot"):
                    self.assertEqual(check(client)["status"],"verified")

    def test_missing_symbol(self):
        data=request(self.path,"random_missing_symbol_xyz",share=True)
        self.assertEqual(data["status"],"clarify")
        self.assertNotIn("handoff",data)

    def test_no_untracked_contracts(self):
        (self.root/"missing.py").write_text('bus.publish("private.orders",order)')
        sync(self.path)
        self.assertNotIn("private.orders",str(request(self.path)))


class Measurements(unittest.TestCase):
    def test_paired(self):
        rows=[dict(project="p",arm=arm,accepted=True,input_tokens=23,output_tokens=5,calls=2,
                   cached_input=None,billed_usd="0.45",seconds=3.6) for arm in ("native","agentnet")]
        study=dict(client="codex",model="test",runs=rows)
        self.assertIsNone(summarize(study)["totals"]["native"]["usd_per_accepted"])
        study["setup_usd"]={"native":"0","agentnet":"0.05"}
        self.assertEqual(summarize(study)["totals"]["agentnet"]["usd_per_accepted"],"0.50000000")
        with self.assertRaises(ValueError):
            summarize(dict(study,runs=rows[:1]))
        with self.assertRaises(ValueError):
            summarize(dict(study,runs=rows*2))
        with self.assertRaises(ValueError):
            summarize(dict(study,runs=[dict(rows[0],prompt="secret"),rows[1]]))
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"sample.json"
            p.write_text(json.dumps(study))
            output=p.with_suffix(".html")
            export([p],output)
            self.assertIn("Developer measurements",output.read_text())
            with self.assertRaises(FileExistsError):
                export([p],output)
