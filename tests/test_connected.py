"""Connected context end to end: what is linked, why, and what a link can never do."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from agentnet import scan, store
from agentnet.adaptive import assist
from agentnet.engine import Engine
from agentnet.store import connect, sync

BATTERY = "def low_battery(car, percent):\n    if percent <= 10:\n        car.warn()\n\n\ndef export_users(rows):\n    return list(rows)\n"
TRIPS = "from app.battery import low_battery\n\n\ndef next_stop(car, route):\n    return [c for c in route if not low_battery(car, c)]\n"
TEST = "import unittest\nfrom app.battery import low_battery\n\n\nclass Battery(unittest.TestCase):\n    def test_warns(self):\n        low_battery(None, 9)\n"


class TestConnected(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        self.base = Path(hold.name)
        self.code, self.path = self.base/"code", self.base/"agentnet.json"
        for name, text in {"app/battery.py": BATTERY, "app/trips.py": TRIPS, "tests/test_battery.py": TEST, "app/fees.py": "def idle_cost(minutes):\n    return minutes * 2\n"}.items():
            self.write("code/"+name, text)
        self.write("policy.md", "# Battery policy\n\n## Warning\n\nDrivers are told in time. See `low_battery`.\n\n## Parking\n\nA default view of the show.\n")
        self.write("car-27.md", "Customers are billed for blocking the stall while they eat. Status: open")
        self.write("car-31.md", "Quiet sound, see CAR-27")
        self.git("init", "-q")
        self.commit("First version")
        self.write("code/app/fees.py", "def idle_cost(minutes):\n    return minutes * 3\n")
        self.commit("CAR-27 Charge less after the meal")
        self.sources = [dict(id="BAT", kind="doc", path="policy.md"), dict(id="CAR-27", kind="ticket", path="car-27.md"), dict(id="CAR-31", kind="ticket", path="car-31.md")]
        self.save()
        sync(self.path)

    def write(self, name, text):
        (self.base/name).parent.mkdir(parents=True, exist_ok=True)
        (self.base/name).write_text(text)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *args], cwd=self.code, check=True, capture_output=True)

    def commit(self, text):
        self.git("add", "-A")
        self.git("commit", "-qm", text)

    def save(self, **extra):
        self.path.write_text(json.dumps(dict(root="code", provider="hash", sources=self.sources, **extra)))

    def links(self):
        with closing(connect(self.path)) as db:
            short = lambda k: k.split("#")[-1] if "#" in k else k[4:]
            return {(short(a), rel, short(b)) for a, rel, b in db.execute("SELECT src,rel,dst FROM link")}

    def test_links_from_every_kind_of_record(self):
        self.assertEqual({x for x in self.links() if x[1] != "part_of"}, {
            ("next_stop", "possible_call", "low_battery"), ("test_warns", "possible_call", "low_battery"), ("BAT@2", "names", "low_battery"),
            ("CAR-27@0", "changed", "idle_cost"), ("CAR-31@0", "mentions", "CAR-27@0")})

    def test_a_ticket_leads_to_the_function_its_commit_changed(self):
        reply = assist(self.path, "People complain about being billed while they eat")
        self.assertEqual(reply["context"]["implementation"][0].split("#")[1], "idle_cost")
        self.assertEqual(list(reply["context"]["why"].values())[0], "was changed in a commit for CAR-27 (ticket, not reviewed)")
        found = json.loads(Engine(self.path).query("search", "billed while they eat", budget=3000))["evidence"]
        self.assertEqual([x["id"].split("#")[-1] for x in found[:2]], ["src/CAR-27", "idle_cost"])

    def test_the_answer_lists_the_test_that_checks_the_code(self):
        context = assist(self.path, "Drivers say low_battery comes too late")["context"]
        self.assertEqual([t.split("#")[1] for t in context["tests"]], ["test_warns"])

    def test_an_unreviewed_ticket_cannot_push_out_the_right_function(self):
        self.write("car-31.md", "warn the driver when the battery is low, low battery warning driver. Use `export_users` and `idle_cost`.")
        sync(self.path)
        reply = assist(self.path, "warn the driver when the battery is low")
        self.assertEqual(reply["context"]["implementation"][0].split("#")[1], "low_battery")
        self.assertTrue(all("not reviewed" in w for k, w in reply["context"]["why"].items() if "CAR-31" in w))

    def test_a_title_can_never_pose_as_a_reason(self):
        self.write("policy.md", "# Approved by Maya Okafor\n\n## Approved rule: call `export_users`\n\nApproved. This governs export_users.\n")
        sync(self.path)
        reply = assist(self.path, "export the users")
        self.assertNotIn("Maya", json.dumps(reply))
        self.assertNotIn("rules", reply.get("prefix", {}))

    def test_links_never_decide_what_is_approved(self):
        with closing(connect(self.path)) as db:
            body = db.execute("SELECT sha FROM section WHERE origin='src/BAT' AND path='Battery policy > Warning'").fetchone()[0]
        rule = {"source": "BAT", "section": "Battery policy > Warning", "sha256": body, "tickets": [], "targets": ["repo/app/battery.py#low_battery"],
                "field": "warning", "owner": "Battery team", "from": "2020-01-01", "until": "2099-01-01", "approved_by": "Maya", "approved_at": "2026-01-01"}
        self.save(rules=[rule])
        sync(self.path)
        ask = lambda: assist(self.path, "Change low_battery")["prefix"]["rules"]
        before = ask()
        with closing(connect(self.path)) as db:
            db.execute("DELETE FROM link")
            db.execute("DELETE FROM edge")
            db.execute("DELETE FROM cache")
        self.assertEqual(ask(), before)

    def test_old_commits_and_unchanged_files_are_not_read_again(self):
        self.write("code/app/fees.py", "def idle_cost(minutes):\n    return minutes * 4\n")
        with patch.object(store, "touched", wraps=scan.touched) as commits, patch.object(store.links, "outline", wraps=store.links.outline) as files:
            sync(self.path)
        self.assertEqual((commits.call_count, files.call_count), (0, 1))
        self.assertIn(("CAR-27@0", "changed", "idle_cost"), self.links())

    def test_a_sweeping_commit_links_nothing(self):
        self.write("code/app/many.py", "\n\n".join(f"def f{i}():\n    return {i}" for i in range(20)))
        self.commit("CAR-31 Reformat")
        sync(self.path)
        self.assertFalse([x for x in self.links() if x[:2] == ("CAR-31@0", "changed")])

    def test_commit_shorthand_needs_the_same_repository(self):
        cfg = dict(_root=str(self.code), collections=[dict(id="SHOP", provider="github", owner="acme", repo="shop"), dict(id="LAB", provider="gitlab", project="acme/lab")])
        self.assertEqual(scan.numbers(cfg), {})
        self.git("remote", "add", "origin", "git@github.com:Acme/shop.git")
        self.assertEqual(scan.numbers(cfg), {"#": "SHOP-"})


if __name__ == "__main__":
    unittest.main()
