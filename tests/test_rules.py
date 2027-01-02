from contextlib import closing, redirect_stderr, redirect_stdout
import http.client
import io
import json
import os
from pathlib import Path
import random
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import patch

from agentnet import app, facts, governance, proposals, review
from agentnet.adaptive import assist
from agentnet.cli import main
from agentnet.store import config, connect, sync

SLA = """# Delivery alerts

Background for the delivery team.

## Express orders

Express orders must alert at 45 minutes of delay. The team needs 15 minutes to act before the one-hour deadline.

Owner: Operations

## Standard orders

Standard orders do not get an alert.
"""
OLD = "# Alerts 2024\n\nThis page is deprecated.\n\n## Express\n\nExpress orders must alert at 60 minutes of delay.\n"
RETURNS = "# Returns\n\n## Refund window\n\nRefunds are paid within 30 days of the order. Final sale items are not eligible.\n"
DISPATCH = "def signal_delay(bus, order, minutes):\n    if order.express and minutes >= 60:\n        bus.publish('orders.delay.v1', order.id)\n"


class TestFacts(unittest.TestCase):
    def test_strength(self):
        cases = {"Express orders must alert at 45 minutes.": "required", "Refunds are paid within 14 days.": "limit",
                 "Final sale items are not eligible.": "forbidden", "TLS 1.2 is allowed only where TLS 1.3 is unavailable.": "allowed",
                 "Use no more than 3 attempts.": "limit", "Spending should not surpass $5,000 per year.": "limit",
                 "Cards are only provided to team members.": "allowed", "Partner agrees not to resell the product.": "forbidden",
                 "Do not send the proposal early.": "forbidden",
                 "The role may or may not become available.": None, "Demotions are not always a step back.": None,
                 "If signatures are required stage the letter in the tool.": None, "You should attach a PDF.": None,
                 "Must we do this?": None, "Revenue grew 45 percent in FY23.": None, "Click the button that must be green.": None,
                 "If the ticket is late, send the reminder message.": None, "Managers must include the following:": None, "Short.": None}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(facts.strength(text), expected)

    def test_lists_and_tables_keep_their_introduction(self):
        found = facts.find("Each request must include:\n\n- The order number\n- A reason\n\nDo not:\n\n* Share the file\n\n"
                           "| Tier | Minutes |\n| --- | --- |\n| Express | 45 |\n| Standard | none |\n")
        rules = [(f["quote"], f["strength"], f.get("lead"), f.get("header")) for f in found if f["kind"] == "rule"]
        self.assertEqual(rules, [("The order number", "required", "Each request must include:", None), ("A reason", "required", "Each request must include:", None),
                                 ("Share the file", "forbidden", "Do not:", None), ("| Express | 45 |", "limit", None, "| Tier | Minutes |")])
        self.assertEqual(found[-1]["values"], [dict(number=45, unit="minute", op="at")])

    def test_values(self):
        read = lambda text: [(v["op"], v["number"], v["unit"]) for v in facts.values(text)]
        for text, expected in {"at least 48 hours (2 days)": [(">=", 48, "hour"), ("", 2, "day")], "no later than ten (10) business days": [("<=", 10, "day")],
                               "must not exceed $5,000": [("<=", 5000, "$")], "more than 30 days": [(">", 30, "day")], "under 10%": [("<", 10, "percent")],
                               "30 days or more": [(">=", 30, "day")], "version 1.2 of page 4": [], "$10k": [("", 10000, "$")]}.items():
            with self.subTest(text):
                self.assertEqual(read(text), expected)

    def test_reasons_owners_dates_and_status(self):
        found = facts.find("Owner: Returns operations\n\nThis rule is effective from 2026-01-01.\n\nWe do this to avoid double refunds.\n\n"
                           "This policy replaces the 2024 page.\n\nThis page is superseded by POL-9.\n\n**DRI:** Ana Silva\n")
        read = {k: [f.get("value") for f in found if f["kind"] == k] for k in ("owner", "date", "reason", "replaces")}
        self.assertEqual(read, dict(owner=["Returns", "Ana Silva"], date=["2026-01-01"], reason=[None], replaces=["newer", "outdated"]))

    def test_code_comments_and_headings_are_not_rules(self):
        text = "---\n\n## You must read this\n\n```\nusers must log in\n```\n\n<!-- staff must\nsign in -->\n\n{{% must %}}\n"
        self.assertEqual([f for f in facts.find(text) if f["kind"] == "rule"], [])

    def test_every_quote_is_exact(self):
        rng = random.Random(5)
        parts = ["Orders must ship within 2 days.", " ", "\n", "\n\n", "- ", "1. ", "> ", "| a | 3 |", "| Days |", "|---|", "```", "e.g. ", "**Owner:** Bo Li", "<!--", "-->",
                 "must:", "Dr. X may not go! ", "\u00a0", "\u201cOnly staff may enter.\u201d ", "#", "## H"]
        for _ in range(500):
            text = "".join(rng.choices(parts, k=25))
            for fact in facts.find(text):
                self.assertEqual(text[fact["offset"]:fact["offset"]+len(fact["quote"])], fact["quote"])
                self.assertEqual(fact["line"], text[:fact["offset"]].count("\n")+1)
                self.assertIn(fact.get("lead") or "", text)

    def test_hostile_text_is_cheap(self):
        started = time.monotonic()
        for text in ("e.g. A "*17000, "["*120000, "(/"*60000, "must "*24000, "1,000"*24000, "a.\n"*40000, "| "*60000, "if "*40000, "**"*60000):
            facts.find(text)
        self.assertLess(time.monotonic()-started, 20)


class Workspace(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        self.base = Path(hold.name)
        (self.base/"code").mkdir()
        self.write("code/dispatch.py", DISPATCH)
        self.write("code/returns.py", "def refund(order, days):\n    if days > 14:\n        return None\n    return order.total\n")
        self.write("sla.md", SLA)
        self.write("old.md", OLD)
        self.write("returns.md", RETURNS)
        self.write("ticket.md", "OPS-12. Late alerts. See SLA-3 and signal_delay.")
        self.path = self.base/"agentnet.json"
        self.path.write_text(json.dumps(dict(root="code", allow_folder=True, provider="hash", sources=[
            dict(id="OPS-12", kind="ticket", path="ticket.md"), dict(id="SLA-3", kind="policy", path="sla.md"),
            dict(id="OLD", kind="doc", path="old.md"), dict(id="RET", kind="doc", path="returns.md")])))
        sync(self.path)

    def write(self, name, text):
        (self.base/name).write_text(text)

    def cards(self):
        with closing(connect(self.path)) as db:
            return {c["source"]: c for c in proposals.propose(db, config(self.path))["proposals"]}

    def choice(self, **change):
        card = self.cards()["SLA-3"]
        return dict(dict(id=card["id"], action="approve", field="alert_time", owner="Operations", targets=["repo/dispatch.py#signal_delay"],
                         tickets=[], check=0, until="2035-01-01"), **dict({"from": "2026-01-01"}, **change))

    def approve(self, **change):
        session = review.Session(self.path, "Maya Okafor")
        session.decide(self.choice(**change))
        sync(self.path)
        return json.loads(self.path.read_text())["rules"][-1]


class TestProposals(Workspace):
    def test_page_code_and_older_page_are_lined_up(self):
        card = self.cards()["SLA-3"]
        self.assertEqual([f["kind"] for f in card["facts"]], ["rule", "reason", "owner"])
        self.assertEqual((card["owner"], card["tickets"]), ("Operations", ["OPS-12"]))
        self.assertEqual(card["code"][0]["basis"], "linked through OPS-12")
        check = card["checks"][0]
        self.assertEqual((check["operator"], check["expected"], check["observed"], check["status"], check["line"]), (">=", 45, [">=", 60], "different", 2))
        self.assertEqual([(d["id"], d["outdated"]) for d in card["disagrees"]], [("OLD", True)])
        self.assertTrue(self.cards()["OLD"]["outdated"])
        self.assertEqual(proposals.listing(self.path)["proposals"][0]["source"], "SLA-3")

    def test_opposite_side_of_a_limit(self):
        check = self.cards()["RET"]["checks"][0]
        self.assertEqual((check["target"], check["operator"], check["expected"], check["observed"]), ("repo/returns.py#refund", ">", 30, [">", 14]))

    def test_a_named_constant_is_read_through(self):
        for code, seen in (("LIMIT = 14\n\n\ndef refund(order, days):\n    if days > LIMIT:\n        return None\n    return order.total\n", ([">", 14], 1)),
                           ("LIMIT = 14\n\n\ndef refund(order, days):\n    return days <= LIMIT\n", (["<=", 14], 1)),
                           ("LIMIT = 14\nLIMIT = 20\n\n\ndef refund(order, days):\n    if days > LIMIT:\n        return None\n", None),
                           ("LIMIT = 14\n\n\ndef refund(order, days):\n    LIMIT = 3\n    if days > LIMIT:\n        return None\n", None)):
            with self.subTest(code):
                self.write("code/returns.py", code)
                sync(self.path)
                with closing(connect(self.path)) as db:
                    row = governance.locate(db, "repo/returns.py#refund")
                    self.assertEqual(governance.comparisons(row, governance.constants(db, row)).get("days"), seen)

    def test_unrelated_pages_get_no_code(self):
        self.write("returns.md", "# Travel\n\nHotel bookings must use the corporate portal.\n")
        sync(self.path)
        self.assertEqual(self.cards()["RET"]["code"], [])

    def test_only_changed_pages_are_read_again(self):
        self.write("returns.md", RETURNS+"\nRefunds must go to the original card.\n")
        with patch.object(facts, "find", wraps=facts.find) as find:
            sync(self.path)
        self.assertEqual({c.args[0].split("\n")[0] for c in find.call_args_list}, {"# Returns", "## Refund window"})

    def test_tickets_and_chat_are_not_sources_of_rules(self):
        self.write("ticket.md", "OPS-12. Everyone must get 90 days.")
        sync(self.path)
        self.assertNotIn("OPS-12", self.cards())

    def test_rule_choices_are_checked(self):
        card = self.cards()["SLA-3"]
        bad = [dict(field="Bad Name"), dict(field=""), dict(owner="x"), dict(owner="a\nb"), dict(until="2020-01-01"), dict(until="soon"), dict(targets=[], tickets=[]),
               dict(targets=["repo/other.py#x"]), dict(targets="x"), dict(check=4), dict(check=True), dict(targets=[], tickets=["OPS-12"], check=0)]
        for change in bad:
            with self.subTest(change), self.assertRaises(ValueError):
                proposals.build_rule(card, self.choice(**change), "Maya")
        with self.assertRaisesRegex(ValueError, "6,000"):
            proposals.build_rule(dict(card, bindable=False), self.choice(), "Maya")


class TestApproval(Workspace):
    QUESTION = "Customers hear about late express orders too late"

    def test_an_approved_rule_answers_without_a_ticket(self):
        self.assertNotIn("prefix", assist(self.path, self.QUESTION))
        rule = self.approve()
        self.assertEqual((rule["approved_by"], rule["targets"], rule["check"]["expected"]), ("Maya Okafor", ["repo/dispatch.py#signal_delay"], 45))
        for task in (self.QUESTION, "Change signal_delay", "Update the SLA policy for express alert delay"):
            with self.subTest(task):
                reply = assist(self.path, task)
                self.assertEqual(reply["status"], "inspect")
                self.assertIn("45 minutes", reply["prefix"]["rules"]["alert_time"]["rule"])
                self.assertNotIn("check", reply["prefix"]["rules"]["alert_time"])
                check = reply["context"]["checks"][0]
                self.assertEqual((check["status"], check["required"], check["observed"]), ("drift", [">=", 45], [">=", 60]))
        # The fix, with lines added above it, turns the check green.
        self.write("code/dispatch.py", "# moved\n\n"+DISPATCH.replace("60", "45"))
        sync(self.path)
        check = assist(self.path, "Change signal_delay")["context"]["checks"][0]
        self.assertEqual((check["status"], check["line"]), ("match", 4))
        self.write("code/dispatch.py", DISPATCH.replace("minutes >= 60", "late(minutes)"))
        sync(self.path)
        self.assertEqual(assist(self.path, "Change signal_delay")["context"]["checks"][0]["status"], "unknown")

    def test_a_page_with_two_rules_answers_with_the_one_that_was_asked_about(self):
        self.write("code/battery.py", "def low_battery(car, percent):\n    if percent <= 10:\n        car.warn_driver()\n")
        self.write("code/charging.py", "def stop_fast_charge(session, percent):\n    if percent >= 80:\n        session.stop()\n")
        self.write("battery.md", "# Battery policy\n\n## Low battery warning\n\nThe app must warn the driver when the battery is at 20 percent or less.\n\n"
                   "## Fast charging\n\nFast charging must stop when the battery is at 80 percent or more.\n")
        document = json.loads(self.path.read_text())
        document["sources"].append(dict(id="BAT", kind="policy", path="battery.md"))
        self.path.write_text(json.dumps(document))
        sync(self.path)
        target = {"Low battery warning": "repo/battery.py#low_battery", "Fast charging": "repo/charging.py#stop_fast_charge"}
        for order in (list(target), list(target)[::-1]):
            self.path.write_text(json.dumps(dict(document, rules=[])))
            sync(self.path)
            session = review.Session(self.path, "Maya Okafor")
            for name in order:
                card = next(c for c in session.cards.values() if c["section"].endswith(name))
                session.decide(dict(id=card["id"], action="approve", field=proposals.slug(name), owner="Battery team", targets=[target[name]], tickets=[],
                                    until="2035-01-01", **{"from": "2026-01-01"}))
            sync(self.path)
            for task, field in (("Drivers say the low battery warning comes too late. Please fix it.", "low_battery_warning"),
                                ("Fast charging stops too early", "fast_charging")):
                with self.subTest(task, first=order[0]):
                    self.assertEqual(list(assist(self.path, task)["prefix"]["rules"]), [field])

    def test_ticket_route_carries_the_check(self):
        self.approve(tickets=["OPS-12"])
        reply = assist(self.path, "Fix OPS-12")
        self.assertEqual((reply["mode"], reply["context"]["checks"][0]["status"]), ("policy", "drift"))

    def test_a_governed_file_is_never_waved_through(self):
        self.assertEqual(assist(self.path, "Rename a variable in refund()")["status"], "bypass")
        session = review.Session(self.path, "Maya")
        session.decide(self.choice(id=self_id(session, "RET"), targets=["repo/returns.py#refund"], field="refund_days"))
        sync(self.path)
        reply = assist(self.path, "Rename a variable in refund()")
        self.assertEqual((reply["status"], reply["context"]["checks"][0]["status"]), ("inspect", "drift"))

    def test_an_edit_pauses_the_rule_until_it_is_reviewed_again(self):
        self.approve()
        self.assertNotIn("SLA-3", self.cards())
        self.write("sla.md", SLA.replace("Background", "More background"))
        sync(self.path)
        self.assertEqual(assist(self.path, "Change signal_delay")["status"], "inspect")
        self.write("sla.md", SLA.replace("45", "40"))
        sync(self.path)
        reply = assist(self.path, "Change signal_delay")
        self.assertEqual((reply["status"], "changed" in reply["context"]["questions"][0]), ("clarify", True))
        self.assertTrue(self.cards()["SLA-3"]["changed"])
        self.approve()
        rules = json.loads(self.path.read_text())["rules"]
        self.assertEqual([r["check"]["expected"] for r in rules], [40])
        self.assertEqual(assist(self.path, "Change signal_delay")["status"], "inspect")

    def test_scope_and_dates_still_apply(self):
        rule = self.approve()
        document = json.loads(self.path.read_text())
        document["rules"] = [dict(rule, scope={"region": "north"})]
        self.path.write_text(json.dumps(document))
        sync(self.path)
        self.assertEqual(assist(self.path, "Change signal_delay")["context"]["questions"], ["Specify region."])
        self.assertEqual(assist(self.path, "Change signal_delay", {"region": "north"})["status"], "inspect")
        self.assertNotIn("prefix", assist(self.path, "Change signal_delay", {"region": "south"}))

    def test_dismissed_rules_stay_dismissed_until_the_text_changes(self):
        session = review.Session(self.path, "Maya")
        session.decide(dict(id=self.cards()["RET"]["id"], action="dismiss"))
        self.assertNotIn("RET", self.cards())
        sync(self.path)
        self.assertNotIn("RET", self.cards())
        self.write("returns.md", RETURNS.replace("30", "60"))
        sync(self.path)
        self.assertIn("RET", self.cards())

    def test_stale_or_repeated_decisions_are_refused(self):
        session, choice = review.Session(self.path, "Maya"), self.choice()
        self.write("sla.md", SLA.replace("45", "40"))
        sync(self.path)
        with self.assertRaisesRegex(ValueError, "changed after"):
            session.decide(choice)
        self.assertNotIn("rules", json.loads(self.path.read_text()))
        session = review.Session(self.path, "Maya")
        choice = self.choice()
        session.decide(choice)
        with self.assertRaisesRegex(ValueError, "Already decided"):
            session.decide(choice)
        with self.assertRaisesRegex(ValueError, "stale"):
            review.Session(self.path, "Maya")

    def test_two_rules_cannot_share_a_name_for_the_same_code(self):
        session = review.Session(self.path, "Maya")
        first = self.choice()
        session.decide(first)
        with self.assertRaisesRegex(ValueError, "Another rule"):
            session.decide(dict(first, id=self_id(session, "OLD"), check=None))

    def test_manifest_rules_are_validated(self):
        rule = self.approve()
        for change in (dict(targets=["dispatch.py"]), dict(targets="x"), dict(targets=[], check=None, approved_by=""), dict(check=dict(rule["check"], expected="45")),
                       dict(check=dict(rule["check"], target="repo/a.py#b")), dict(check=dict(rule["check"], extra=1))):
            document = json.loads(self.path.read_text())
            document["rules"] = [dict(rule, **change)]
            other = self.base/"bad.json"
            other.write_text(json.dumps(document))
            with self.subTest(change), self.assertRaises(ValueError):
                config(other)


def self_id(session, source):
    return next(k for k, c in session.cards.items() if c["source"] == source)


class TestScreen(Workspace):
    def setUp(self):
        super().setUp()
        self.session = review.Session(self.path, "Maya Okafor")
        self.server, address = review.serve(self.session)
        self.key, self.port = address.split("#")[1], self.server.server_port
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, **headers):
        sent = {"X-AgentNet-Key": self.key, "Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, None if body is None else body if isinstance(body, (str, bytes)) else json.dumps(body), sent)
        reply = connection.getresponse()
        data = reply.read()
        connection.close()
        return reply.status, data, reply

    def test_page_and_data(self):
        status, page, reply = self.call("GET", "/", X_AgentNet_Key="")
        self.assertEqual(status, 200)
        self.assertNotIn(self.key.encode(), page)
        self.assertNotIn(b"innerHTML", page)
        self.assertIn("default-src 'none'", reply.getheader("Content-Security-Policy"))
        status, data, _ = self.call("GET", "/api/review")
        self.assertEqual((status, json.loads(data)["reviewer"], len(json.loads(data)["proposals"])), (200, "Maya Okafor", 3))

    def test_requests_need_the_key_and_the_exact_host(self):
        choice = self.choice()
        for headers in (dict(X_AgentNet_Key="wrong"), dict(X_AgentNet_Key=""), dict(Host="evil.test"), dict(Host=f"localhost:{self.port}")):
            with self.subTest(headers):
                self.assertEqual(self.call("GET", "/api/review", **headers)[0], 403)
                self.assertEqual(self.call("POST", "/api/decide", choice, **headers)[0], 403)
        self.assertEqual(self.call("POST", "/api/decide", choice, Content_Type="text/plain")[0], 400)
        self.assertEqual(self.call("POST", "/api/decide", "x"*100001)[0], 400)
        for body in ("nope", "[]", dict(action="erase"), dict(action="approve", id="x")):
            self.assertEqual(self.call("POST", "/api/decide", body)[0], 400)
        self.assertNotIn("rules", json.loads(self.path.read_text()))

    def test_approve_and_finish(self):
        status, data, _ = self.call("POST", "/api/decide", self.choice())
        self.assertEqual((status, json.loads(data)), (200, dict(done="approve", left=2)))
        self.assertEqual(json.loads(self.path.read_text())["rules"][0]["approved_by"], "Maya Okafor")
        self.assertEqual(self.call("POST", "/api/finish", {})[0], 200)

    def test_it_only_starts_from_a_terminal(self):
        with self.assertRaisesRegex(ValueError, "human step"):
            review.run(self.path, "Maya", browser=False)
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["-c", str(self.path), "review", "--no-browser"]), 2)
            self.assertEqual(main(["-c", str(self.path), "rules", "--source", "SLA-3"]), 0)
        self.assertEqual([p["source"] for p in json.loads(out.getvalue())["proposals"]], ["SLA-3"])

    def test_finishing_applies_the_rules(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        self.server.shutdown()

        def reviewer(session, port):
            session.decide(self.choice())
            server, address = review_serve(session, port)
            Thread(target=lambda: (time.sleep(.2), server.shutdown()), daemon=True).start()
            return server, address
        review_serve = review.serve
        # These tests may run inside an agent, where approving is refused.
        plain = patch.dict(os.environ, dict.fromkeys(app.AGENT_SHELLS, ""))
        with plain, patch.object(review, "serve", reviewer), patch("sys.stdin", Terminal()), patch("sys.stderr", Terminal()):
            result = review.run(self.path, "Maya", browser=False)
        self.assertEqual((result["approved"], result["left"]), (1, 2))
        self.assertEqual(assist(self.path, "Change signal_delay")["status"], "inspect")


if __name__ == "__main__":
    unittest.main()
