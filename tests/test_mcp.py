import asyncio
import importlib.util
import json
import sys
from unittest import skipUnless
from tests.test_engine import Fixture


@skipUnless(importlib.util.find_spec("mcp"),"install AgentNet's mcp extra")
class TestMCP(Fixture):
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
                             {"change_brief","inspect_evidence","find_context","change_impact","discover_requirements","map_requirements","decision_timeline","extract_links","explore_graph","recall_handover"})
            self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
            async def run(name,**args):
                result=await client.call_tool(name,args)
                self.assertFalse(result.isError,str(result))
                self.assertIsNone(result.structuredContent)
                return json.loads(result.content[0].text)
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
