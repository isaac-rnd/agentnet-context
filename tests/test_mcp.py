import asyncio
import importlib.util
import json
import sys
from unittest import skipUnless
from tests.test_engine import Fixture


@skipUnless(importlib.util.find_spec("mcp"),"install AgentNet's mcp extra")
class TestMCP(Fixture):
    def test_reviewed_diff(self):
        from tools.demo_behavior import example
        folder=self.root/"trial"
        example(folder)
        async def check():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            args=["-m","agentnet","-c",str(folder/"business.json"),"serve",
                  "--base",str(folder/"base.json"),"--candidate",str(folder/"candidate.json")]
            args.extend(["--reference",str(folder/"fixed.json"),"--mutants",str(folder/"candidate.json")])
            params=StdioServerParameters(command=sys.executable,args=args)
            async with asyncio.timeout(40), stdio_client(params) as (r,w), ClientSession(r,w) as client:
                await client.initialize()
                tools={t.name:t for t in (await client.list_tools()).tools}
                self.assertTrue(tools["behavior_diff"].annotations.readOnlyHint)
                self.assertNotIn("base",tools["behavior_diff"].inputSchema["properties"])
                query=dict(ticket="RET-42",scope={"product":"shop"})
                brief=await client.call_tool("change_brief",dict(query,examples=True))
                self.assertEqual(len(json.loads(brief.content[0].text)["examples"]),9)
                report=await client.call_tool("behavior_diff",query)
                self.assertEqual(json.loads(report.content[0].text)["first_case"]["id"],"south")
                summary=await client.call_tool("pr_summary",query)
                self.assertIn("FAIL",json.loads(summary.content[0].text)["markdown"])
                selected=await client.call_tool("select_regressions",query)
                self.assertEqual(json.loads(selected.content[0].text)["selected"][0]["id"],"south")
                self.assertNotIn("mutants",tools["select_regressions"].inputSchema["properties"])
                (folder/"candidate.json").write_text("{}")
                report=await client.call_tool("behavior_diff",query)
                self.assertEqual(json.loads(report.content[0].text)["status"],"unknown")
        asyncio.run(check())

    def test_intelligence(self):
        from agentnet.store import sync
        path=self.root/"autonomous.json"
        snapshot=sync(path)["snapshot"]
        async def check():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            params=StdioServerParameters(command=sys.executable,args=["-m","agentnet","-c",str(path),"serve"])
            async with asyncio.timeout(40), stdio_client(params) as (r,w), ClientSession(r,w) as client:
                await client.initialize()
                ticket={"ticket":"OPS-12"}
                for name,query,field,value in [
                    ("rule_drift",ticket,"status","drift"),
                    ("decision_context",ticket,"status","review"),
                    ("service_impact",{"key":"repo/dispatch.py","snapshot":snapshot},"downstream",["alerts","delivery"])]:
                    response=await client.call_tool(name,query)
                    self.assertFalse(response.isError)
                    self.assertEqual(json.loads(response.content[0].text)[field],value)
        asyncio.run(check())

    def test_stdio(self):
        asyncio.run(self.exercise())

    async def exercise(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params=StdioServerParameters(command=sys.executable,
            args=["-m","agentnet","-c",str(self.path),"serve"])
        async with asyncio.timeout(40), stdio_client(params) as (r,w), ClientSession(r,w) as client:
            info=await client.initialize()
            self.assertTrue(info.protocolVersion)
            tools=(await client.list_tools()).tools
            self.assertEqual({t.name for t in tools},
                             {"adaptive_context","implementation_plan","resume_plan","route_context","change_brief","inspect_evidence","find_context","change_impact","discover_requirements","map_requirements","decision_timeline","extract_links","explore_graph","recall_handover"})
            self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
            async def run(name,**args):
                result=await client.call_tool(name,args)
                self.assertFalse(result.isError,str(result))
                self.assertIsNone(result.structuredContent)
                return json.loads(result.content[0].text)
            from agentnet.planning import request
            packet=request(self.path,"RET-42",{"product":"shop"},share=True)
            reused=await run("resume_plan",handle=packet["handoff"])
            fresh=await run("implementation_plan",query="RET-42",scope={"product":"shop"})
            self.assertEqual(reused["rules"],fresh["rules"])
            self.assertEqual(reused["snapshot"],fresh["snapshot"])
            adaptive=await run("adaptive_context",task="RET-42",scope={"product":"shop"})
            self.assertEqual(adaptive["prefix"]["rules"]["return_window"]["id"],"src/POL-9")
            again=await run("adaptive_context",task="RET-42",scope={"product":"shop"},since=adaptive["fingerprint"])
            self.assertEqual(again["status"],"reuse")
            route=await run("route_context",query="RET-42",scope={"product":"shop"})
            self.assertEqual(route["route"],"ticket")
            retry=await run("route_context",query="RET-42",scope={"product":"shop"},since=route["receipt"])
            self.assertEqual(retry["delivery"],"delta")
            self.assertTrue(retry["repeated"])
            await run("find_context",query="days")
            self.assertTrue((await run("find_context",query="days"))["repeated"])
            a=await run("change_brief",ticket="RET-42",scope={"product":"shop"})
            self.assertEqual(a["status"],"inspect")
            ref={"key":a["evidence"][0]["id"],"snapshot":a["snapshot"]}
            self.assertIn("days <= 14",(await run("inspect_evidence",**ref))["record"]["body"])
            self.assertIn("RET-42",str(await run("change_impact",**ref)))
            self.assertIn("return_allowed",str(await run("find_context",query="returns")))
            found = await run("discover_requirements", source="POL-9")
            self.assertEqual(found["status"], "provisional")
            self.assertTrue(found["evidence"])
            mapped = await run("map_requirements", source="POL-9")
            self.assertEqual(mapped["status"], "provisional")
            self.assertIn("compact", mapped["reason"])
            ranked = await run("explore_graph", query="RET-42")
            self.assertIn("score", ranked["evidence"][0])
            ref["snapshot"]="wrong"
            self.assertTrue((await client.call_tool("inspect_evidence",ref)).isError)
