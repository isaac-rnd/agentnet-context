from pathlib import Path
import json
from unittest import TestCase

from tools.eval_context import run


class TestContext(TestCase):
    def test_measurements_match_published_fixture(self):
        measurements = run()
        data = Path(__file__).resolve().parents[1] / "docs/context.json"
        self.assertEqual(json.loads(data.read_text()), measurements)
        for row in measurements["results"]:
            self.assertLessEqual(row["discovery_units"], row["discovery_budget"])
            if row["method"] == "map":
                self.assertTrue(row["complete"])
