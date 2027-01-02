import json
import unittest

from agentnet.adaptive import assist
from agentnet.engine import Engine
from agentnet.features import canonical, count
from agentnet.reply import brief
from tests.test_applies import NEED, TestApplies as Battery


class TestReply(Battery):
    def both(self, text, **more):
        full = assist(self.path, text, **more)
        return full, brief(full)

    def test_nothing_that_matters_is_lost(self):
        full, short = self.both(NEED[0][0])
        text = canonical(short)
        for name, rule in full["prefix"]["rules"].items():
            kept = next(r for r in short["rules"] if r["name"] == name)
            self.assertEqual([kept[k] for k in ("rule", "owner", "approved_by", "until", "matched_on")], [rule[k] for k in ("rule", "owner", "approved_by", "until", "matched_on")])
        self.assertEqual(short["checks"], [dict(rule="low_battery_warning", status="drift", code="repo/app/battery.py#low_battery, line 3",
                                                code_says="percent <= 10", rule_says="percent <= 20")])
        for row in full["context"]["context"]:
            self.assertIn(canonical(row["excerpt"])[1:-1], text)
        self.assertIn("safety", short)
        self.assertLess(count(text, {}), .72*count(canonical(full), {}))

    def test_every_id_works_in_the_next_call(self):
        _, short = self.both(NEED[0][0])
        for row in short["code"]:
            found = json.loads(Engine(self.path).query("inspect", row["id"], budget=3000, snapshot=short["snapshot"]))
            self.assertEqual(found["record"]["id"], row["id"])
        self.assertEqual(assist(self.path, NEED[0][0], since=short["since"])["status"], "reuse")

    def test_doubt_stays_visible(self):
        _, short = self.both("Write a haiku about deployment")
        self.assertIn("No approved rule", short["authority"])
        _, short = self.both("Show the nearest charger on the map")
        self.assertNotIn("rules", short)
        self.assertEqual(short["possible_rules"][0]["matched_on"], ["charger"])
        for packet in (dict(status="bypass", reason="x"), dict(status="clarify", context=dict(questions=["Which ticket?"]))):
            self.assertEqual(brief(packet).get("questions"), packet.get("context", {}).get("questions"))


del Battery
if __name__ == "__main__":
    unittest.main()
