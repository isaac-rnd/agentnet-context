import json
from contextlib import closing
import os
import time
from unittest.mock import patch

from agentnet.connectors import IDENTITY, RemoteRecord
from agentnet.engine import Engine
from agentnet.graph import export
from agentnet.store import connect, sync
from tests.test_connectors import CASES
from tests.test_engine import Fixture


@patch.dict(os.environ, {"VIEWER": "Bearer fixture"})
class Upstream(Fixture):
    def configure(self, provider="github"):
        self.cfg["permission_seconds"] = 120
        self.cfg["sources"].append(dict(id="R1", provider=provider, auth_env="VIEWER",
                                         kind="doc", upstream_id="123", **CASES[provider][0]))
        self.path.write_text(json.dumps(self.cfg))

    def test_all_providers(self):
        for provider, (route, field) in IDENTITY.items():
            with self.subTest(provider):
                self.configure(provider)
                calls = []

                def get(host, url, headers):
                    calls.append((host, url))
                    self.assertEqual(headers["Authorization"], "Bearer fixture")
                    if url == route:
                        return {field: "123"}
                    return CASES[provider][2]

                result = sync(self.path, get)
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][0], calls[1][0])
                self.assertEqual(result["access"]["verified_records"], 1)
                self.cfg["sources"].pop()

    def test_no_conditional_reads(self):
        self.configure()
        calls = []
        def get(host, url, headers):
            calls.append(url)
            self.assertNotIn("If-None-Match", headers)
            if url == "/user":
                return {"id": 123}
            record = RemoteRecord(title="Test", body="Reader")
            record.etag = '"demo"'
            return record
        self.cfg["sources"].append(dict(self.cfg["sources"][-1], id="R2", number=8))
        self.path.write_text(json.dumps(self.cfg))
        for _ in range(2):
            result = sync(self.path, get)
            self.assertEqual(result["access"]["verified_records"], 2)
        self.assertEqual(calls.count("/user"), 2)
        self.assertEqual(len(calls), 6)

    def test_revocation_invalidates_every_read_path(self):
        self.configure()
        def ok(host, url, headers):
            return {"id": 123} if url == "/user" else {"title":"Review", "body":"Allowed"}
        def revoked(host, url, headers):
            if url == "/user":
                return {"id": 123}
            raise ValueError("Remote HTTP 403")
        sync(self.path, ok)
        self.engine.query("search","Allowed")
        self.engine.query("search","Allowed")
        self.assertEqual(self.engine.last_cache, "memory")
        with self.assertRaisesRegex(ValueError, "403"):
            sync(self.path, revoked)
        for engine in (self.engine, Engine(self.path)):
            with self.assertRaises(ValueError):
                engine.query("search","Allowed")
        with self.assertRaises(ValueError):
            export(self.path, "src/R1", self.root / "denied.html")
        with closing(connect(self.path)) as db:
            for table in ("ft", "node", "edge", "cache"):
                self.assertFalse(db.execute("SELECT 1 FROM " + table).fetchone())
        sync(self.path, ok)
        self.assertIn("Allowed", self.engine.query("search","Allowed"))

    def test_reader_mismatch(self):
        self.configure()
        for record in ({}, {"id": "999"}, {"id": "123", "active": False}):
            with self.assertRaisesRegex(ValueError, "reader"):
                sync(self.path, lambda *_: record)

    def test_expiry(self):
        self.configure()
        sync(self.path, lambda *_: {"id":123, "title":"Allowed", "body":"OK"})
        self.engine.query("search", "Allowed")
        with patch("time.time", return_value=time.time()+121):
            with self.assertRaises(ValueError):
                self.engine.query("search", "Allowed")

    def test_incomplete_binding(self):
        self.configure()
        del self.cfg["sources"][-1]["upstream_id"]
        with self.assertRaisesRegex(ValueError, "Every remote record"):
            self.refresh()

    def test_unverified_adapter(self):
        self.configure("slack")
        with self.assertRaisesRegex(ValueError, "Every remote record"):
            sync(self.path, lambda *_: {})

    def test_shared_host_mixed_readers(self):
        self.configure()
        self.cfg["sources"].append(dict(self.cfg["sources"][-1], id="R2", upstream_id="234"))
        with self.assertRaisesRegex(ValueError, "single delegated reader"):
            self.refresh()
