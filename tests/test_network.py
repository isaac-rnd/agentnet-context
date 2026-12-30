import json
import os
import subprocess
import time
from unittest.mock import patch

from agentnet.discovery import conflicts
from agentnet.engine import Engine
from agentnet.store import sync
from tests.test_engine import Fixture


class TestNetwork(Fixture):
    def setUp(self):
        super().setUp()
        self.path = self.root / "network.json"
        self.cfg = json.loads(self.path.read_text())
        self.engine = Engine(self.path)
        self.meta = sync(self.path)

    def task(self):
        return json.loads(self.engine.query("brief", "OPS-12", as_of="2026-12-30"))

    def test_event(self):
        self.assertEqual(self.task()["evidence"][1]["via"][-1][1], "possible_event:orders.delay.v1")
        (self.root / "alerts/worker.py").write_text("def receive(topic):\n    subscribe(topic)\n")
        with self.assertRaises(ValueError):
            self.task()
        self.assertEqual(sync(self.path)["changed"], 1)
        self.assertNotIn("possible_event", str(self.task()))

    def test_git_heads(self):
        for directory in ("orders", "alerts"):
            def git(*args):
                return subprocess.check_output(["git", "-C", self.root / directory,
                    "-c", "user.name=test", "-c", "user.email=test@example.org", *args])
            git("init", "-q")
            git("add", ".")
            git("commit", "-qm", "setup")
        self.cfg.pop("allow_folder")
        heads = self.refresh()["head"]
        self.assertNotEqual(heads["main"], heads["alerts"])
        self.assertIn("possible_event", str(self.task()))

    def test_overlap(self):
        self.cfg["repositories"]["other"] = "alerts"
        with self.assertRaises(ValueError):
            self.refresh()

    def test_conflicting_policy(self):
        self.assertEqual(self.task()["status"], "inspect")
        self.cfg = json.loads((self.root / "conflict.json").read_text())
        self.refresh()
        self.assertEqual(self.task()["status"], "clarify")
        self.assertIn("OLD-1", str(self.task()))
        self.cfg["rules"][1]["until"] = "2026-12-01"
        self.refresh()
        self.assertEqual(self.task()["status"], "inspect")

    def test_duration_and_polarity(self):
        def compare(a, b):
            return list(conflicts({1: dict(id="a", rule=a), 2: dict(id="b", rule=b)}))
        self.assertFalse(compare("Returns must wait 60 minutes.", "Returns shall wait 1 hour."))
        self.assertTrue(compare("Users must pay.", "Users must not pay."))
        self.assertFalse(compare("Members must pay.", "Guests must not pay."))

    def test_discovery(self):
        response = json.loads(self.engine.query("discover", "SLA-3"))
        self.assertEqual(response["status"], "provisional")
        self.assertEqual(len(response["evidence"]), 2)
        self.assertEqual(response["evidence"][0]["durations"], ["45 minutes"])
        with self.assertRaises(ValueError):
            self.engine.query("discover", "absent")

    def test_revoke(self):
        self.cfg.update(principal="dev", access_file="grant.json")
        grant = self.root / "grant.json"
        data = dict(principal="dev", expires=int(time.time()) + 600,
                    sources=[x["id"] for x in self.cfg["sources"]])
        grant.write_text(json.dumps(data))
        self.refresh()
        self.task()
        self.task()
        self.assertEqual(self.engine.last_cache, "memory")
        for change in (dict(principal="other"), dict(expires=1), dict(sources=["OPS-12"])):
            grant.write_text(json.dumps({**data, **change}))
            with self.assertRaises(ValueError):
                self.task()
            with self.assertRaises(ValueError):
                Engine(self.path).query("search", "express")

    @patch.dict(os.environ, {"EXAMPLE_AUTH": "Bearer synthetic"})
    @patch("agentnet.connectors.http.client.HTTPSConnection")
    def test_conditional(self, connection):
        self.cfg["sources"].append(dict(id="NEW", kind="doc", provider="github",
                                         owner="owner", repo="repo", number=1, auth_env="EXAMPLE_AUTH"))
        client = connection.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.getheader.return_value = '"v1"'
        response.read.return_value = b'{"title":"Sample","body":"text"}'
        first = self.refresh()
        response.status = 304
        second = sync(self.path)
        self.assertEqual(client.request.call_args.kwargs["headers"]["If-None-Match"], '"v1"')
        self.assertEqual(first["snapshot"], second["snapshot"])
        self.assertEqual(second["changed"], 0)
        os.environ["EXAMPLE_AUTH"] = "Bearer changed"
        response.status = 403
        with self.assertRaises(ValueError):
            sync(self.path)
        self.assertNotIn("If-None-Match", client.request.call_args.kwargs["headers"])
        with self.assertRaises(ValueError):
            self.task()
