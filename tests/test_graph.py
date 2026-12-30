from agentnet.graph import export
from agentnet.store import sync
from tests.test_engine import Fixture


class TestGraph(Fixture):
    def test_export(self):
        path = self.root / "network.json"
        sync(path)
        dest = self.root / "graph.html"
        self.assertEqual(export(path, "src/OPS-12", dest)["nodes"], 4)
        text = dest.read_text(encoding="utf8")
        self.assertIn("configured_for", text)
        self.assertIn("possible_event:orders.delay.v1", text)
        self.assertNotIn("OLD-1", text)
        with self.assertRaises(FileExistsError):
            export(path, "src/OPS-12", dest)
        with self.assertRaises(ValueError):
            export(path, "src/OPS-12", self.root / "alerts/leak.html")

    def test_text_is_data_and_stale_reads_fail(self):
        dest = self.root / "graph.html"
        record = self.root / "records/request.md"
        record.write_text("</script><script>alert(1)</script>")
        with self.assertRaises(ValueError):
            export(self.path, "src/RET-42", dest)
        self.assertFalse(dest.exists())
        sync(self.path)
        export(self.path, "src/RET-42", dest)
        self.assertNotIn("</script><script>", dest.read_text(encoding="utf8"))
