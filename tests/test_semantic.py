import importlib.util
import json
import shutil
import unittest
from contextlib import closing
from unittest.mock import patch

from agentnet.compact import DEFAULT, train
from agentnet.features import digest
from agentnet.store import connect, sync
from tests.test_engine import Fixture


class Semantic(Fixture):
    def setUp(self):
        super().setUp()
        self.cfg["provider"] = "compact"
        (self.root / "shop/events.py").write_text(
            "def delivery_overdue(age):\n    return age > 8\n")
        (self.root / "shop/test_events.py").write_text(
            "from events import delivery_overdue as due\n"
            "def test_event():\n    assert due(10)\n")
        self.refresh()

    def test_neural_retrieval(self):
        query = "parcel delay"
        def search(mode):
            return json.loads(self.engine.query("search", query, mode=mode))["evidence"]
        self.assertFalse(search("lexical"))
        best = search("flat")[0]
        self.assertIn("delivery_overdue",best["id"])
        self.assertEqual(best["ranks"],{"vector":1})
        self.assertTrue(any(x["kind"]=="test" and x.get("why","").startswith("calls ") for x in search("graph")))

    def test_missing_vocabulary(self):
        result=json.loads(self.engine.query("search","zzzqwx"))
        self.assertEqual(result["evidence"],[])

    def test_unlinked_rule(self):
        (self.root/"records/request.md").write_text("Handle late shipments and parcel delay.")
        (self.root/"records/change.md").write_text("A previous unrelated behavior.")
        p=self.root/"records/policy.md"
        p.write_text("Notify on late delivery.")
        self.cfg["rules"][0]["sha256"]=digest(p.read_bytes())
        self.refresh()
        brief=self.brief()
        self.assertEqual(brief["status"],"unmapped")
        self.assertEqual(brief["evidence"][0]["basis"],"similarity")
        self.assertIn("delivery_overdue",brief["evidence"][0]["id"])
        self.assertEqual(brief["evidence"][1]["basis"],"candidate caller")
        self.cfg["rules"]=[]
        self.refresh()
        self.assertEqual(self.brief()["status"],"clarify")

    def test_custom_model_file_invalidates_cache(self):
        file=self.root/"encoder.json"
        shutil.copy(DEFAULT,file)
        self.cfg["encoder_file"]=file.name
        self.refresh()
        a=self.brief()
        file.write_bytes(file.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"stale"):
            self.brief()
        self.refresh()
        self.assertNotEqual(a["snapshot"],self.brief()["snapshot"])

    def test_provider_switch(self):
        self.cfg["provider"]="hash"
        result=self.refresh()
        self.assertEqual(result["changed"],result["indexed"])
        self.assertEqual(sync(self.path)["changed"],0)
        with closing(connect(self.path)) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT DISTINCT length(vec) FROM node")],[768])

    def test_explicit_ticket_ids_only(self):
        self.cfg["rules"][0]["tickets"]="RET-42"
        with self.assertRaises(ValueError):
            self.refresh()

    def test_failed_incremental_batch_invalidates_reads(self):
        self.cfg.update(provider="ollama",model="fake",embedding_port=1234)
        def reply(port,path,data):
            return {"embeddings":[[1,0] for _ in data["input"]]}
        with patch("agentnet.features.local_post",side_effect=reply):
            self.refresh()
        (self.root/"shop/events.py").write_text("def delayed(): pass")
        with patch("agentnet.features.local_post",return_value={"embeddings":[[1,0,0]]}):
            with self.assertRaisesRegex(ValueError,"dimensions"):
                sync(self.path)
        with self.assertRaisesRegex(ValueError,"stale"):
            self.brief()

    @unittest.skipUnless(importlib.util.find_spec("numpy"),"optional train dependency")
    def test_train_and_use_private_vocabulary(self):
        data=[["send cairn","crystal peak"],["orange ribbon","raven coast"]]
        model=train(data,steps=50)
        file=self.root/"local.json"
        file.write_text(json.dumps(model))
        self.cfg["encoder_file"]=file.name
        (self.root/"shop/crystal.py").write_text("def crystal_peak(): pass")
        self.refresh()
        hit=json.loads(self.engine.query("search","send cairn"))["evidence"][0]
        self.assertIn("crystal_peak",hit["id"])
