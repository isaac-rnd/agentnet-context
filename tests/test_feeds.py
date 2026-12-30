import json
import os
from contextlib import closing
from unittest.mock import patch
from agentnet.store import connect, state, sync
from tests.test_engine import Fixture

BASE = "/v1.0/sites/org/lists/tasks/items/delta"
LINK = "https://graph.microsoft.com" + BASE


@patch.dict(os.environ, {"READ": "Bearer example"})
class Feeds(Fixture):
    def configure(self, **fields):
        self.cfg["sources"].append(dict(id="FEED", incremental=True, kind="doc", **fields))
        self.path.write_text(json.dumps(self.cfg))

    def test_pages_reuse_delete(self):
        self.configure(provider="sharepoint", site="org", list="tasks", item="1",
                       auth_env="READ", fields=["Title"])
        paths = []
        def get(host, path, headers):
            paths.append(path)
            if path == BASE:
                return {"value":[{"id":"1"}],"@odata.nextLink":LINK+"?page=2"}
            if path.endswith("page=2"):
                return {"value":[{"id":"2"}],"@odata.deltaLink":LINK+"?cursor=1"}
            if path.endswith("cursor=1"):
                return {"value":[], "@odata.deltaLink":LINK+"?cursor=2"}
            if path.endswith("cursor=2"):
                return {"value":[{"id":"1","deleted":{}}],"@odata.deltaLink":LINK+"?cursor=3"}
            return {"fields":{"Title":"UniqueFeedText"}}
        first = sync(self.path,get)
        self.assertEqual(first["feed_pages"], 2)
        self.assertIn("UniqueFeedText", self.engine.query("search","UniqueFeedText"))
        second = sync(self.path,get)
        self.assertEqual(first["snapshot"],second["snapshot"])
        self.assertEqual(len(paths),4)
        self.assertEqual(sync(self.path,get)["deleted_records"],["src/FEED"])
        self.assertNotIn("UniqueFeedText", self.engine.query("search","UniqueFeedText"))
        with closing(connect(self.path)) as db:
            for table in ("node","ft"):
                self.assertFalse(db.execute(f"SELECT 1 FROM {table} WHERE id='src/FEED'").fetchone())

    def test_cursor_rollback(self):
        self.configure(provider="sharepoint", site="org", list="tasks", item="1",
                       auth_env="READ", fields=["Title"])
        sync(self.path, lambda *_: {"value":[],"@odata.deltaLink":LINK+"?cursor=1"})
        for invalid in ("https://other.example/"+BASE+"?id=3", LINK.replace("tasks","other")+"?page=3"):
            with self.assertRaises(ValueError):
                sync(self.path,lambda *_: {"value":[],"@odata.nextLink":invalid})
            with closing(connect(self.path)) as db:
                self.assertIn("cursor=1", str(state(db)["feeds"]))
            with self.assertRaises(ValueError):
                self.engine.query("search","returns")

    def test_github(self):
        self.configure(provider="github",owner="example",repo="store",number=2)
        paths = []
        def get(host,path,headers):
            paths.append(path)
            if "since=" in path:
                return []
            if "page=2" in path:
                return []
            if "per_page" in path:
                return [dict(number=n,updated_at="2026-01-02T00:00:00Z") for n in range(1,101)]
            return {"title":"Review","body":"Active"}
        self.assertEqual(sync(self.path,get)["feed_pages"],2)
        self.assertEqual(sync(self.path,get)["changed"],0)
        self.assertIn("since=", paths[-1])
        self.assertEqual(len(paths),4)

    def test_policy_rejected(self):
        self.cfg["sources"][1]["incremental"] = True
        with self.assertRaises(ValueError):
            self.refresh()
