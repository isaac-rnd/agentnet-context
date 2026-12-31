from pathlib import Path
import json
import os
import subprocess
import sys
import time
from unittest.mock import patch

from agentnet.access import manage
from agentnet.onboard import onboard,hook,integrate
from agentnet.store import sync
from tests.test_engine import Fixture


class Release(Fixture):
    def test_start_from_subdirectory(self):
        project=self.root/"shop"
        def git(*args):
            subprocess.run(["git","-C",project,"-c","user.name=Demo","-c","user.email=demo@example.org",*args],check=True)
        git("init","-q")
        git("add",".")
        git("commit","-qm","Start")
        with patch("pathlib.Path.home",return_value=self.root):
            first=onboard(project/"returns.py")
            self.assertTrue(first["created"])
            self.assertIn("return_allowed",first["first_key"])
            self.assertFalse(Path(first["manifest"]).is_relative_to(project))
            self.assertFalse(onboard(project)["created"])
            self.assertEqual(subprocess.check_output(["git","-C",project,"status","--porcelain"]),b"")

    def test_hooks_and_exports(self):
        event=dict(prompt="patient note RET-42",cwd=str(self.root/"shop"),hook_event_name="UserPromptSubmit")
        data=hook(self.path,event,{"product":"shop"})
        text=data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("North",text)
        self.assertNotIn("patient note",text)
        self.assertIn("clarify",str(hook(self.path,event,{})))
        self.assertFalse(hook(self.path,dict(event,cwd=str(self.root)),{}))
        self.assertFalse(hook(self.path,dict(event,prompt="unrelated"),{}))
        out=self.root/"clients"
        result=integrate(self.path,out,{"product":"shop"})
        self.assertFalse(result["installed"])
        self.assertIn("route_context",(out/"agentnet.agent.md").read_text())
        if os.name=="posix":
            import shlex
            args=json.loads((out/"claude-settings.json").read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
            actual=subprocess.check_output(shlex.split(args),input=json.dumps(event),text=True,cwd=event["cwd"])
            self.assertEqual(json.loads(actual),data)
        with self.assertRaises(FileExistsError):
            integrate(self.path,out,{})

    def test_access_expiry(self):
        self.brief()
        manage(self.path,suspend=True)
        with self.assertRaises(ValueError):
            self.brief()
        with self.assertRaises(ValueError):
            sync(self.path)
        report=manage(self.path,minutes=1)
        self.assertEqual(report["status"],"ready")
        self.assertEqual(report["valid_until"],report["local_until"])
        with patch("time.time",return_value=time.time()+61):
            with self.assertRaises(ValueError):
                self.brief()
            with self.assertRaises(ValueError):
                sync(self.path)
        manage(self.path,resume=True)
        self.assertEqual(self.brief()["status"],"inspect")

    def test_dashboard_no_content(self):
        out=self.root/"sources.html"
        manage(self.path,html=out)
        text=out.read_text()
        self.assertIn("POL-9",text)
        self.assertNotIn("Only North",text)
        self.assertNotIn(str(self.root),text)
        with self.assertRaises(ValueError):
            manage(self.path,html=self.root/"shop/access.html")

    def test_suspension_interrupts_writer(self):
        from agentnet.store import gather
        def pause(*args):
            manage(self.path,suspend=True)
            return gather(*args)
        with patch("agentnet.store.gather",side_effect=pause):
            with self.assertRaises(ValueError):
                sync(self.path)
        self.assertEqual(manage(self.path)["status"],"suspended")
