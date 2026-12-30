from contextlib import closing
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from agentnet.store import connect, sync
from agentnet.engine import Engine


class TestSelfIndex(unittest.TestCase):
    def test_package_sources_are_indexed(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "code"
            root.mkdir()
            sources = list((Path(__file__).resolve().parents[1] / "agentnet").glob("*.py"))
            for file in sources:
                if file.read_text(encoding="utf8").strip():
                    shutil.copy(file, root)
            cfg = Path(t) / "self.json"
            cfg.write_text(json.dumps({"root": "code", "allow_folder": True}))
            sync(cfg)
            with closing(connect(cfg)) as db:
                indexed = {row[0] for row in db.execute("SELECT DISTINCT origin FROM node")}
            self.assertEqual(indexed, {"repo/" + f.name for f in root.glob("*.py")})
            data = json.loads(Engine(cfg).query("search", "require_fresh", budget=3000))
            self.assertTrue(any(hit["id"].endswith("#require_fresh") for hit in data["evidence"]))
