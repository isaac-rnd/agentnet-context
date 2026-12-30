import json
from contextlib import closing
from agentnet.engine import Engine
from agentnet.graph import export
from agentnet.store import connect, sync
from tests.test_engine import Fixture


class Mapping(Fixture):
    def setUp(self):
        super().setUp()
        self.path = self.root / "fulfillment.json"
        self.cfg = json.loads(self.path.read_text())
        self.code = self.root / "fulfillment"
        self.engine = Engine(self.path)
        sync(self.path)

    def mapped(self):
        return json.loads(self.engine.query("map", "OPS-24", budget=3000))["evidence"]

    def calls(self):
        sync(self.path)
        with closing(connect(self.path)) as db:
            return list(db.execute("SELECT src,dst FROM edge WHERE rel='possible_call'"))

    def test_links(self):
        java, ts = self.mapped()
        self.assertIn("deliveryOverdue", java["id"])
        self.assertIn("testBoundary", java["possible_test_callers"][0])
        self.assertIn("exponentialBackoff", ts["id"])
        self.assertIn("testDelay", ts["possible_test_callers"][0])
        self.assertIn("45 minutes", java["requirement"]["quote"])
        self.assertEqual(json.loads(self.engine.query("brief", "OPS-24"))["status"], "clarify")
        self.assertEqual(export(self.path, "src/OPS-24", self.root/"links.html", semantic=True)["edges"], 4)
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM edge").fetchone()[0], 2)

    def test_abstain_and_invalidate(self):
        self.mapped()
        (self.code / "web/alias.ts").write_text((self.code / "web/retry.ts").read_text())
        with self.assertRaises(ValueError):
            self.mapped()
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.mapped()[1]["decision"], "ambiguous")
        (self.root / "records/fulfillment.md").write_text("Zzzz must qqq.")
        sync(self.path)
        self.assertEqual(self.mapped()[0]["decision"], "below_threshold")

    def test_overload(self):
        p = self.code / "java/Dispatch.java"
        p.write_text(p.read_text().rstrip()[:-1] + " public static int deliveryOverdue() { return 0; }\n}")
        self.assertEqual(len(self.calls()), 1)

    def test_false_calls(self):
        p = self.code / "web/retry.test.ts"
        p.write_text("""import { exponentialBackoff as delay } from './retry';
export function testDelay() {
  // delay(3)
  return 'delay(4)'; /* delay(5) */
}
export function testOther(delay: Function) { return delay(2); }
""")
        self.assertEqual(len(self.calls()), 1)

    def test_missing_module(self):
        p = self.code / "web/retry.test.ts"
        p.write_text(p.read_text().replace("./retry.js", "./missing.js"))
        self.assertEqual(len(self.calls()), 1)

    def test_static_import(self):
        p = self.code / "java/DispatchTest.java"
        p.write_text(p.read_text().replace("import orders.Dispatch;", "import static orders.Dispatch.deliveryOverdue;")
                     .replace("assert Dispatch.", "assert "))
        self.assertEqual(len(self.calls()), 2)

    def test_cross_repo(self):
        self.cfg["repositories"] = {"other": "other"}
        (self.root / "other").mkdir()
        (self.root / "other/Caller.java").write_text(
            "package checks; import orders.Dispatch; class Caller { void testGo() { Dispatch.deliveryOverdue(1); } }")
        self.refresh()
        self.assertEqual(len(self.calls()), 2)

    def test_same_line_overloads_are_unresolved(self):
        p = self.code / "java/Dispatch.java"
        p.write_text("package orders; class Dispatch { static int deliveryOverdue() { return 0; } "
                     "static int deliveryOverdue(int x) {\n return x;\n} }")
        self.assertEqual(len(self.calls()), 1)

    def test_brief_keeps_inference_provisional(self):
        from agentnet.features import digest
        source = self.root / "records/terms.md"
        source.write_text("The express threshold is 45 minutes.")
        self.cfg["sources"].append(dict(id="SLA", kind="policy", path="records/terms.md"))
        self.cfg["rules"] = [{"source":"SLA", "field":"express", "tickets":["OPS-24"],
                              "from":"2026-01-01", "until":"2030-01-01", "owner":"Example",
                              "sha256":digest(source.read_bytes())}]
        self.refresh()
        result = json.loads(self.engine.query("brief", "OPS-24", as_of="2026-12-30", budget=3000))
        self.assertEqual(result["status"], "unmapped")
        self.assertEqual(sum(item.get("relation") == "may_implement" for item in result["evidence"]), 2)
