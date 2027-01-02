"""A rule must reach the requests it is about, and stay away from all others."""
import json
from pathlib import Path
import tempfile
import unittest

from agentnet import features, review
from agentnet.adaptive import assist
from agentnet.store import sync

FILES = {}
W = FILES.__setitem__
W('code/app/battery.py','def low_battery(car, percent):\n    """Warn the driver."""\n    if percent <= 10:\n        car.warn_driver("Low battery")\n\n\ndef stop_fast_charge(car, percent):\n    if percent >= 80:\n        car.stop()\n')
W('code/app/trips.py','from app.battery import low_battery\n\n\ndef next_stop(car, route):\n    """Plan the next charger on the route."""\n    return [c for c in route.chargers if not low_battery(car, c.percent)]\n')
W('code/app/billing.py','def refund(order, days):\n    if days > 30:\n        return None\n    return order.total\n\n\ndef invoice_pdf(order):\n    return render("invoice", order)\n')
W('code/app/login.py','def sign_in(user, password, failures):\n    if failures >= 10:\n        raise Locked()\n    return check(user, password)\n')
W('code/app/search.py','def find_charger(text, chargers):\n    """Search chargers by name."""\n    return [c for c in chargers if text.lower() in c.name.lower()]\n\n\ndef show(x):\n    return x\n\n\ndef update(x):\n    return x\n')
W('code/tests/test_battery.py','from app.battery import low_battery\n\n\ndef test_low():\n    assert low_battery\n')
W('battery.md','# Battery policy\n\n## Low battery warning\n\nThe app must warn the driver when the battery is at 20 percent or less.\n\nReason: cold weather drains the battery faster, so 10 percent is too late to reach a charger.\n\nOwner: Battery team\n\n## Fast charging\n\nFast charging must stop when the battery is at 80 percent or more.\n\nOwner: Charging team\n')
W('money.md','# Money\n\n## Refund window\n\nRefunds must be paid only within 14 days of the order. The card company charges us after that.\n\nOwner: Finance\n')
W('login.md','# Accounts\n\n## Sign in\n\nAccounts must lock after 3 failed sign in attempts.\n\nOwner: Security team\n')
L, F, R = "low_battery_warning", "fast_charging", "refund_window"
NEED=[("Drivers say the low battery warning comes too late. Please fix it.",L),("warn people earlier when the battery runs low",L),("The batery warning is too late in winter",L),("Customers wait too long for a refund, refund them faster",R),("change the refund window",R),("Accounts should lock sooner after failed sign in attempts","sign"),("stop fast charging a bit earlier to protect the battery",F),("low battery alert threshold",L)]
NONE=["translate the emails to German","make the site faster","Upgrade the Python version in CI","Dark mode please","Write tests for search","Show the nearest charger on the map","Write a haiku about deployment","Fix the readme typo","Add a product rating of one to five stars","Change the text color of the page to dark blue","Support brotli responses","Add CSV export for invoices","Rename find_charger to search_charger","Search should ignore accents","update the dependencies","Show the battery icon in the header","Send the invoice by email","log every request to a file","cache the list of chargers for an hour","What does next_stop do?"]
TARGETS = {"Low battery warning": "battery.py#low_battery", "Fast charging": "battery.py#stop_fast_charge",
           "Refund window": "billing.py#refund", "Sign in": "login.py#sign_in"}


class TestApplies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hold = tempfile.TemporaryDirectory()
        cls.addClassCleanup(hold.cleanup)
        cls.base, cls.path = Path(hold.name), Path(hold.name)/"agentnet.json"
        for name, text in FILES.items():
            (cls.base/name).parent.mkdir(parents=True, exist_ok=True)
            (cls.base/name).write_text(text)
        cls.path.write_text(json.dumps(dict(root="code", allow_folder=True, provider="hash", sources=[
            dict(id=k, kind="doc", path=p) for k, p in (("BAT", "battery.md"), ("MON", "money.md"), ("ACC", "login.md"))], rules=[])))
        sync(cls.path)
        session = review.Session(cls.path, "Maya Okafor")
        view = session.view()
        for p in view["proposals"]:
            target = "repo/app/" + TARGETS[p["section"].split(" > ")[-1]]
            found = [c["target"] for c in p["code"]]
            checks = [i for i, c in enumerate(p["checks"]) if c["target"] == target]
            session.decide(dict(id=p["id"], action="approve", field=p["field"], owner=p["owner"] or "Team", **{"from": view["today"]}, until=view["until"],
                                targets=[target] if target in found else [], anywhere=target not in found, tickets=[], **({"check": checks[0]} if checks else {})))
        sync(cls.path)

    def ask(self, text):
        reply = assist(self.path, text)
        context = reply.get("context", {})
        return reply, list(reply.get("prefix", {}).get("rules", {})), [r["name"] for r in context.get("possible_rules", {}).get("rules", [])], context

    def test_the_rule_that_was_asked_about_applies(self):
        hits = 0
        for text, wanted in NEED:
            _, applied, possible, context = self.ask(text)
            with self.subTest(text):
                self.assertIn(wanted, [*applied, *possible, *context.get("other_rules", [])])
            hits += wanted in applied
        self.assertGreaterEqual(hits, 6)

    def test_other_requests_never_get_a_rule_or_a_code_warning(self):
        for text in NONE:
            _, applied, possible, context = self.ask(text)
            with self.subTest(text):
                self.assertEqual((applied, context.get("checks")), ([], None))

    def test_a_match_says_why_and_who_approved_it(self):
        rule = self.ask(NEED[0][0])[0]["prefix"]["rules"][L]
        self.assertEqual((rule["approved_by"], rule["matched_on"][:2]), ("Maya Okafor", ["battery", "low"]))

    def test_nothing_in_common_is_a_short_answer(self):
        reply, _, possible, context = self.ask("Write a haiku about deployment")
        self.assertEqual((reply["status"], possible, sorted(context["other_rules"])), ("unmatched", [], sorted([L, F, R, "sign"])))
        self.assertLess(len(json.dumps(reply)), 700)

    def test_plain_words_are_not_function_names(self):
        for text in ("Show the battery icon and update the page", "update the dependencies"):
            reply, _, _, context = self.ask(text)
            with self.subTest(text):
                self.assertNotIn(reply["status"], ("clarify", "bypass"))
        self.assertTrue(features.written("show", "Rename `show` to display"))
        self.assertTrue(features.written("show", "Rename show() to display"))
        self.assertTrue(features.written("find_charger", "Rename find_charger"))
        self.assertFalse(features.written("show", "Show the map"))

    def test_an_expired_or_changed_rule_is_named_but_never_applied(self):
        document = json.loads(self.path.read_text())
        kept = self.path.read_text()
        try:
            for rule in document["rules"]:
                rule.update({"from": "2020-01-01", "until": "2021-01-01"})
            self.path.write_text(json.dumps(document))
            sync(self.path)
            _, applied, possible, context = self.ask(NEED[0][0])
            self.assertEqual((applied, context.get("checks")), ([], None))
            first = context["possible_rules"]["rules"][0]
            self.assertEqual((first["name"], first["state"], "rule" in first), (L, "approval ended 2021-01-01", False))
        finally:
            self.path.write_text(kept)
            sync(self.path)


if __name__ == "__main__":
    unittest.main()
