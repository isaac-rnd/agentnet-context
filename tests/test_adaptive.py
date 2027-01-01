import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from agentnet.access import manage
from agentnet.adaptive import assist,prompt
from agentnet.features import canonical,count
from agentnet.onboard import hook,integrate
from agentnet.store import config,sync
from tests.test_engine import Fixture
from tools.demo_preflight import prepare


class Adaptive(Fixture):
    def test_skip_without_ranking_or_prompt(self):
        with patch("agentnet.adaptive.build",side_effect=AssertionError):
            for task in ["Rename return_allowed","Fix returns.py","Update keyword-only options on return_allowed"]:
                packet=assist(self.path,task)
                self.assertEqual(packet["status"],"bypass")
                self.assertEqual(prompt(packet),"")
        self.assertEqual(assist(self.path,"Fix returns.py",{"product":"shop"})["status"],"clarify")

    def test_ambiguous_is_not_a_local_shortcut(self):
        (self.root/"shop"/"second.py").write_text("def return_allowed(): return True")
        sync(self.path)
        self.assertEqual(assist(self.path,"Fix return_allowed")["status"],"clarify")
        self.assertNotEqual(assist(self.path,"Fix missing.py")["status"],"bypass")

    def test_ticket_precedes_local_edit(self):
        for task in ("Fix return_allowed RET-42","Fix eligibility","Fix RET-42 and UNK-10","Adjust RET-99"):
            self.assertEqual(assist(self.path,task)["status"],"clarify")
        scoped=assist(self.path,"Fix return_allowed RET-42",{"product":"shop"})
        self.assertIn("North",scoped["prefix"]["rules"]["return_window"]["rule"])
        self.assertEqual(scoped["context"]["evidence"][0]["checkout_path"],"returns.py")

    def test_repeat_only_for_retained_evidence(self):
        scope={"product":"shop"}
        result=assist(self.path,"Review RET-42",scope)
        token=result["fingerprint"]
        self.assertEqual(prompt(result),prompt(assist(self.path,"Fix RET-42",scope)))
        again=assist(self.path,"Review RET-42",scope,since=token)
        self.assertEqual(again["status"],"reuse")
        self.assertEqual(prompt(again),"")
        self.assertEqual(assist(self.path,"RET-42",{},since=token)["status"],"clarify")
        self.assertNotIn("fingerprint",prompt(result))
        self.refresh()
        renewed=assist(self.path,"RET-42",scope,since=token)
        self.assertNotEqual(renewed["fingerprint"],token)
        self.assertIn("North",prompt(renewed))

    def test_permissions_and_freshness_even_on_repeat(self):
        token=assist(self.path,"RET-42",{"product":"shop"})["fingerprint"]
        manage(self.path,suspend=True)
        with self.assertRaises(ValueError):
            assist(self.path,"RET-42",{"product":"shop"},since=token)
        manage(self.path,resume=True)
        self.refresh()
        (self.root/"records/policy.md").write_text("All approved")
        with self.assertRaises(ValueError):
            assist(self.path,"Fix returns.py")
        self.refresh()
        self.assertEqual(assist(self.path,"RET-42",{"product":"shop"},since=token)["status"],"clarify")

    def test_guard_and_dependencies(self):
        p=self.root/"autonomous.json"
        sync(p)
        self.assertEqual(assist(p,"Edit signal_delay policy")["status"],"clarify")
        self.assertEqual(assist(p,"Fix signal_delay")["status"],"clarify")
        policy=assist(p,"OPS-12")
        self.assertEqual(policy["context"]["impact"]["downstream"],["alerts","delivery"])
        self.assertEqual(policy["context"]["guard_check"],"drift")
        plan=assist(p,"Downstream impact of signal_delay")
        self.assertEqual(plan["mode"],"impact")
        self.assertNotIn("45 minutes",prompt(plan))
        self.assertNotIn("prefix",plan)

    def test_scope_and_boundaries(self):
        p=prepare(self.root/"reviewed")
        self.assertEqual(assist(p,"Update return_allowed")["status"],"clarify")
        self.assertEqual(assist(p,"RET-42",{"product":"shop"})["context"]["case_count"],112)
        for cap in (256,510,640,1600,5400):
            r=assist(p,"RET-42",{"product":"shop"},window=cap+300,reserve=300)
            for text in [prompt(r),canonical(r)]:
                self.assertLessEqual(count(text,config(p)),cap)
            if cap<=640:
                self.assertEqual(r["status"],"incomplete")
        for kwargs in (dict(reserve=-1),dict(maximum=True),dict(since="123"),dict(scope={"a":5})):
            with self.assertRaises(ValueError):
                assist(p,"test",**kwargs)

    def test_hook_and_cli(self):
        event=dict(prompt="do not echo this RET-42",cwd=str(self.root/"shop"),hook_event_name="UserPromptSubmit")
        body=hook(self.path,event,{"product":"shop"},adaptive=True)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("North",body)
        self.assertNotIn("do not echo",body)
        self.assertFalse(hook(self.path,dict(event,prompt="update return_allowed"),{},adaptive=True))
        out=self.root/"client"
        integrate(self.path,out,{},adaptive=True)
        self.assertIn("--adaptive",(out/"claude-settings.json").read_text())
        cmd=[sys.executable,"-m","agentnet","-c",str(self.path),"assist"]
        self.assertEqual(subprocess.check_output(cmd+["Fix return_allowed","--prompt"]),b"")
        r=subprocess.run(cmd+["RET-42"],capture_output=True)
        self.assertEqual(r.returncode,3)
        self.assertEqual(json.loads(r.stdout)["status"],"clarify")
