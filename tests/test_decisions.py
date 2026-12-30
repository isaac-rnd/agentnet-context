import json
from contextlib import closing
from unittest.mock import patch

from agentnet.store import connect, sync
from tests.test_engine import Fixture


class Decisions(Fixture):
    def timeline(self):
        return json.loads(self.engine.query("timeline", "RET-42", budget=16000))["evidence"]

    def test_history(self):
        with self.assertRaises(ValueError):
            self.timeline()
        self.cfg["decision_history"] = 3
        self.refresh()
        first = self.timeline()
        self.assertTrue(first[0]["related"])
        rule = self.root / "records/policy.md"
        original = rule.read_bytes()
        rule.write_text("South members only.")
        sync(self.path)
        self.assertFalse(self.timeline()[0]["rules"][0]["digest_matches"])
        rule.write_bytes(original)
        sync(self.path)
        sync(self.path)
        self.assertEqual(len(self.timeline()), 3)
        self.cfg["rules"] = []
        self.refresh()
        self.assertEqual(self.timeline()[0]["rules"], [])
        self.assertEqual(len(self.timeline()), 3)
        self.cfg["decision_history"] = 0
        self.refresh()
        with closing(connect(self.path)) as db:
            self.assertFalse(db.execute("SELECT 1 FROM decisions").fetchone())

    def test_remote_rejected(self):
        self.cfg["decision_history"] = 1
        self.cfg["sources"].append(dict(provider="github",id="NEW",kind="doc"))
        with self.assertRaisesRegex(ValueError, "local-only"):
            self.refresh()

    def test_extraction(self):
        self.cfg["local_llm"] = {"model":"example","port":11434}
        self.refresh()
        item = dict(source="src/RET-42", target="repo/returns.py:1#return_allowed",
                    relation="may_implement",source_quote="approved pilot",target_quote="return_allowed")
        def fake(port, path, data):
            self.assertEqual(path,"/api/chat")
            self.assertEqual(port,11434)
            return {"done":True,"message":{"content":json.dumps({"links":[item]})}}
        with patch("agentnet.assisted.local_post",side_effect=fake):
            for bad in (dict(target="fake"),dict(source_quote="invented quote"),
                        dict(target_quote="made up text"),dict(relation="governs")):
                with patch.dict(item, bad), self.assertRaises(ValueError):
                    self.engine.query("extract","RET-42")
            data = json.loads(self.engine.query("extract","RET-42"))
            self.assertEqual(data["status"], "provisional")
            self.assertEqual(data["evidence"][0]["target"]["quote"], "return_allowed")

    def test_loopback_transport(self):
        from http.server import HTTPServer, BaseHTTPRequestHandler
        from threading import Thread
        received = []

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, body))
                raw = json.dumps({"done": True, "message":{"content":'{"links":[]}'}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        with HTTPServer(("127.0.0.1", 0), Model) as server:
            self.cfg["local_llm"] = {"model":"fixture","port":server.server_port}
            self.refresh()
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                response = self.engine.query("extract", "RET-42")
                self.assertFalse(json.loads(response)["evidence"])
                self.assertEqual(self.engine.query("extract","RET-42"), response)
                self.assertEqual(len(received), 1)
                path, body = received[0]
                self.assertEqual(path, "/api/chat")
                fields = body["format"]["properties"]["links"]["items"]["properties"]
                self.assertEqual(fields["source"]["enum"], ["src/RET-42"])
                self.assertIn("repo/returns.py:1#return_allowed", fields["target"]["enum"])
                self.assertNotIn("repo/returns.py", body["messages"][0]["content"])
                self.assertFalse(body["stream"])
            finally:
                server.shutdown()
                thread.join()
