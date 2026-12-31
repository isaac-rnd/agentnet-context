from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
import json

from agentnet.behavior import read_json
from agentnet.ledger import report
from agentnet.setup_client import setup
from agentnet.store import sync
from tests.test_engine import Fixture, EXAMPLE


class Ledger(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"projection.json"
        self.study=read_json(EXAMPLE/"ledger-claude-code.json")

    def report(self):
        self.path.write_text(json.dumps(self.study))
        return report(self.path)

    def test_rejected_patch_and_ignored_tool(self):
        data=self.report()
        self.assertTrue(data["synthetic"])
        self.assertEqual(data["agentnet"]["total_usd"],"1.60")
        self.assertEqual(data["agentnet"]["usage"]["estimated_api_usd"],"1.4")
        self.assertEqual(data["agentnet"]["usage"]["cache_read_tokens"],200)
        self.assertEqual(data["agentnet"]["ignored"],1)
        self.assertEqual(data["agentnet"]["tool_calls"],8)
        self.assertEqual(data["only_native"],1)
        self.assertEqual(data["savings_percent"],-60)

    def test_no_estimated_savings(self):
        self.study["runs"][0]["charges"]=None
        data=self.report()
        self.assertIsNone(data["native"]["total_usd"])
        self.assertIsNone(data["savings_percent"])
        self.study["runs"][0]["events"]=[]
        self.assertIsNone(self.report()["native"]["usage"]["estimated_api_usd"])

    def test_no_acceptance_or_allocation(self):
        self.study["setup_usd"]["native"]=None
        self.assertIsNone(self.report()["savings_percent"])
        self.study["setup_usd"]["native"]="0"
        self.study["runs"][1]["accepted"]=False
        self.assertIsNone(self.report()["savings_percent"])

    def test_reject_duplicate_billing_or_content(self):
        for key in ("charges","events","pair"):
            first,second=self.study["runs"][0::2]
            old=second[key]
            second[key]=first[key]
            with self.assertRaises(ValueError):
                self.report()
            second[key]=old
        first["events"][0]["prompt"]="never store this"
        with self.assertRaises(ValueError):
            self.report()

    def test_copilot_parent_only(self):
        self.study=read_json(EXAMPLE/"ledger-copilot.json")
        data=self.report()
        self.assertEqual(data["agentnet"]["usage"]["ai_units"],"2")
        self.assertIsNone(data["savings_percent"])
        self.study["runs"][0]["events"].pop(0)
        self.assertIsNone(self.report()["native"]["usage"]["ai_units"])

    def test_missing_arm_bad_units(self):
        self.study["runs"][0]["tool_calls"]=True
        with self.assertRaises(ValueError):
            self.report()
        self.study["runs"].pop(0)
        with self.assertRaises(ValueError):
            self.report()


class Setup(Fixture):
    def test_preview(self):
        for client in ("claude","copilot","vscode"):
            preview=setup(self.path,client)
            self.assertFalse(preview["settings_changed"])
            node=preview["configuration"]["servers" if client=="vscode" else "mcpServers"]["agentnet"]
            self.assertEqual(node["type"],"local" if client=="copilot" else "stdio")
            self.assertEqual(node["args"][-1],"serve")
            self.assertNotIn("probe",preview)
        with self.assertRaises(ValueError):
            setup(self.path,"claude",base=self.path)

    @skipUnless(find_spec("mcp"),"install AgentNet's mcp extra")
    def test_real_probe(self):
        path=self.root/"business.json"
        sync(path)
        data=setup(path,"copilot","RET-42",{"product":"shop"},True)
        self.assertEqual(data["status"],"local_probe_passed")
        self.assertFalse(data["client_verified"])
        self.assertEqual(len(data["probe"]["response"]["examples"]),9)
