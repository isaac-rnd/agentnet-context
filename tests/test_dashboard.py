import json
import os

from agentnet.dashboard import approve, export
from agentnet.engine import Engine
from agentnet.store import sync
from tests.test_engine import Fixture


class Dashboard(Fixture):
    def render(self, text=None):
        if text is not None:
            (self.root/"records/policy.md").write_text(text)
            sync(self.path)
        page = self.root/"review.html"
        export(self.path,"RET-42",page)
        if os.name=="posix":
            self.assertEqual(page.stat().st_mode & 0o777,0o600)
        html = page.read_text("utf8")
        payload = html.split('id="payload">')[1].split("</script>")[0]
        return json.loads(payload)["rules"][0]

    def test_approval(self):
        data = self.render("Pilot members get 21 days.")
        self.assertEqual(self.brief()["status"],"clarify")
        receipt = self.root/"receipt.json"
        receipt.write_text(json.dumps(data["receipt"]))
        before = self.path.read_bytes()
        dest = self.root/"approved.json"
        approve(self.path,receipt,dest)
        self.assertEqual(self.path.read_bytes(),before)
        self.cfg["rules"][0]["sha256"]=data["revision"]
        self.assertEqual(json.loads(dest.read_text()),self.cfg)
        sync(dest)
        brief = Engine(dest).query("brief","RET-42",scope={"product":"shop"},as_of="2026-12-30")
        self.assertIn("21 days",brief)
        with self.assertRaises(FileExistsError):
            approve(self.path,receipt,self.path)

    def test_stale_and_altered(self):
        record = self.render("Different policy")["receipt"]
        receipt = self.root/"receipt.json"
        dest = self.root/"new.json"
        for update in (dict(after="0"*64),dict(index=False),dict(source="RET-42"),dict(extra="x")):
            receipt.write_text(json.dumps(dict(record,**update)))
            with self.assertRaises(ValueError):
                approve(self.path,receipt,dest)
        receipt.write_text(json.dumps(record))
        (self.root/"records/thread.md").write_text("A new discussion")
        sync(self.path)
        with self.assertRaises(ValueError):
            approve(self.path,receipt,dest)
        self.assertFalse(dest.exists())

    def test_escaping(self):
        text = "</script><b>Untrusted</b>"
        self.assertEqual(self.render(text)["text"],text)
        self.assertNotIn(text,(self.root/"review.html").read_text("utf8"))
        with self.assertRaises(ValueError):
            export(self.path,"RET-42",self.root/"shop/review.html")
        with self.assertRaises(FileExistsError):
            export(self.path,"RET-42",self.root/"review.html")

    def test_incomplete(self):
        data = self.render("word "*640)
        self.assertIsNone(data["receipt"])
        self.assertIsNone(data["text"])

    def test_unchanged(self):
        self.assertIsNone(self.render()["receipt"])
