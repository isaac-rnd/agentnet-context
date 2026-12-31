import asyncio
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agentnet.behavior import review
from agentnet.cli import main
from agentnet.expressions import expand
from agentnet.preflight import analyze, preflight, render, staged
from agentnet.scan import git
from agentnet.setup_client import setup
from agentnet.store import sync
from tools.demo_preflight import FAULTS, ROOT, SHOP, TARGET, prepare, stage


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/"lab"
        self.path = prepare(self.folder)
        self.root = self.folder/"shop"
        self.source = self.root/"returns.py"

    def fault(self):
        return stage(self.path,SHOP.replace(*FAULTS["region"]))[1]

    def test_variants_and_actual_fixture_tests(self):
        for name, fault in FAULTS.items():
            with self.subTest(name=name):
                _, result = stage(self.path,SHOP.replace(*fault))
                self.assertEqual(result["status"], "fail")
                file = self.folder/("test_"+name+".py")
                preflight(self.path, test_file=file)
                # Run only controlled synthetic fixture code. Never run a user's checkout.
                script = file.read_text()+"\ntest_agentnet_0()"
                def run():
                    return subprocess.run([sys.executable,"-B","-c",script],cwd=self.root,
                                          capture_output=True,timeout=10)
                broken = run()
                self.assertIn(b"AssertionError", broken.stderr)
                self.assertEqual(stage(self.path,SHOP)[1]["status"],"pass")
                self.assertEqual(run().returncode,0)

    def test_pair_and_budget(self):
        full = self.fault()["reports"][0]
        self.assertEqual(full["counts"],dict(unexpected_change=3,intended_change=3,preserved=106))
        reply = preflight(self.path)
        row = reply["reports"][0]
        self.assertNotIn("cases",row)
        self.assertEqual(row["first"]["id"],"C001")
        self.assertEqual(row["contrast"]["field"],"region")
        self.assertEqual(row["contrast"]["case"]["id"],"C009")
        self.assertEqual(preflight(self.path,256)["status"],"incomplete")
        self.assertIn("patch_preflight",setup(self.path,"copilot")["configuration"]["mcpServers"]["agentnet"]["tools"])

    def test_stage_mismatch_and_stale(self):
        self.fault()
        self.source.write_text(SHOP)
        with self.assertRaises(ValueError):
            preflight(self.path)
        sync(self.path)
        self.assertEqual(preflight(self.path)["status"],"unknown")
        git(self.root,"add","returns.py")
        self.assertEqual(preflight(self.path)["status"],"pass")

    def test_empty_other_and_unbound(self):
        self.assertEqual(preflight(self.path)["status"],"unknown")
        stage(self.path,SHOP)
        (self.root/".env").write_text("PRIVATE CONTENT")
        git(self.root,"add",".env")
        result = preflight(self.path)
        self.assertEqual(result["unbound_files"],1)
        self.assertEqual(result["status"],"unknown")
        self.assertNotIn(".env",str(result))
        self.assertNotIn("PRIVATE CONTENT",str(result))
        self.assertEqual(self.fault()["status"],"fail")
        git(self.root,"rm","-f","returns.py")
        sync(self.path)
        self.assertEqual(preflight(self.path)["status"],"unknown")

    def test_race(self):
        self.fault()
        raw = staged(self.root,"HEAD")
        with patch("agentnet.preflight.staged", side_effect=[raw,b""]):
            with self.assertRaisesRegex(ValueError,"changed"):
                preflight(self.path)

    def test_policy_and_review_drift(self):
        self.fault()
        policy = self.folder/"records/policy.md"
        old = policy.read_text()
        policy.write_text(old+"More")
        sync(self.path)
        with self.assertRaisesRegex(ValueError,"governed"):
            preflight(self.path)
        policy.write_text(old)
        data = json.loads(self.path.read_text())
        data["tables"][0]["cases"][0]["expected"] = True
        self.path.write_text(json.dumps(data))
        sync(self.path)
        with self.assertRaisesRegex(ValueError,"changed"):
            preflight(self.path)

    def test_review_target_and_baseline(self):
        draft = self.folder/"grid.json"
        for target in ("../returns.py#return_allowed","returns.py#wrong","foo.py#f","returns.py#class"):
            with self.assertRaises(ValueError):
                review(self.folder/"agentnet.json",draft,self.folder/"new.json",target)
        data = json.loads(draft.read_text())
        data["cases"][0]["before"] = 0
        draft.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,"baseline"):
            review(self.folder/"agentnet.json",draft,self.folder/"new.json",TARGET)

    def test_no_project_execution(self):
        marker = self.folder/"unexpected"
        call = f"open({str(marker)!r},'w')"
        for text in (call+"\n"+SHOP, SHOP.replace("not final_sale", "False and "+call),
                     "@decorator\n"+SHOP, SHOP+"\n"+SHOP, SHOP.replace("days, region","region, days"),
                     SHOP.replace("return not", "return obj.field and not")):
            self.assertEqual(stage(self.path,text)[1]["status"],"unknown")
            self.assertFalse(marker.exists())

    def test_large_or_unresolved(self):
        self.assertEqual(stage(self.path,SHOP+"#"+("x"*8200))[1]["status"],"unknown")
        git(self.root,"restore","--source=HEAD","--staged","--worktree","returns.py")
        draft = self.folder/"grid.json"
        data = json.loads(draft.read_text())
        data["cases"][0]["expected"] = None
        draft.write_text(json.dumps(data))
        manifest = self.folder/"agentnet.json"
        sync(manifest)
        updated = self.folder/"partial.json"
        review(manifest,draft,updated,TARGET)
        self.assertEqual(stage(updated,SHOP)[1]["status"],"unknown")

    def test_grid_bounds(self):
        spec = json.loads((ROOT/"examples/cases/returns-grid.json").read_text())
        for change in (dict(domains={"days":list(range(501))}), dict(expected="__import__('os')"),
                       dict(domains={"days":[1,1]},before="days",expected="days")):
            source = self.folder/"spec.json"
            source.write_text(json.dumps(dict(spec,**change)))
            with self.assertRaises(ValueError):
                expand(source,self.folder/"invalid.json")

    def test_export_and_cli(self):
        self.fault()
        out = self.folder/"result.html"
        args = ["-c",str(self.path),"preflight","--html",str(out)]
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(args),1)
        self.assertEqual(json.loads(buf.getvalue())["status"],"fail")
        self.assertIn("C009",out.read_text())
        self.assertNotIn("</script><script>alert",render({"x":"</script><script>alert"}))
        for dest in (out,self.root/"unsafe.html"):
            with self.assertRaises(ValueError):
                preflight(self.path,html=dest)

    @unittest.skipUnless(importlib.util.find_spec("mcp"),"requires MCP")
    def test_stdio(self):
        self.fault()
        async def check():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            params=StdioServerParameters(command=sys.executable,args=["-m","agentnet","-c",str(self.path),"serve"])
            async with asyncio.timeout(40), stdio_client(params) as (r,w), ClientSession(r,w) as client:
                await client.initialize()
                tools={t.name:t for t in (await client.list_tools()).tools}
                tool=tools["patch_preflight"]
                self.assertTrue(tool.annotations.readOnlyHint)
                self.assertEqual(list(tool.inputSchema["properties"]),["budget"])
                brief=await client.call_tool("change_brief",dict(ticket="RET-42",scope={"product":"shop"},focus=True))
                self.assertEqual(json.loads(brief.content[0].text)["case_count"],112)
                first=await client.call_tool("patch_preflight",{})
                self.assertEqual(json.loads(first.content[0].text)["status"],"fail")
                stage(self.path,SHOP)
                fixed=await client.call_tool("patch_preflight",{})
                self.assertEqual(json.loads(fixed.content[0].text)["status"],"pass")
        asyncio.run(check())
