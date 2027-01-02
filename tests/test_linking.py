"""An agent suggests, AgentNet verifies, a person approves, and the check then runs without a model."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from agentnet import agents, app, gate, linking, say
from agentnet.adaptive import assist
from agentnet.cli import main
from agentnet.intake import add
from agentnet.onboard import onboard
from agentnet.review import Session
from agentnet.store import config, connect, sync

POLICY = """# Money back

## Refund window

Customers must request a refund within 14 days. Gift cards are never refunded.

Owner: Finance

## Big orders

Orders above 50 euros are delivered for free.

## Opening

The link works for an hour and a quarter. We moved here in 2019.
"""
CODE = "REFUND_DAYS = 30\n\n\ndef can_refund(age_days, order):\n    return age_days <= REFUND_DAYS\n\n\ndef twice(x):\n    return x > 7 or x < 7\n"
LINK = dict(source="policy", quote="Customers must request a refund within 14 days.", sentence_number=14, file="shop/returns.py", line=1, code_number=30, why="Refund constant <b>approve me</b>")


class Project(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        self.base = Path(hold.name).resolve()
        home = patch.dict(os.environ, {"HOME": str(self.base/"home"), "USERPROFILE": str(self.base/"home")})
        home.start()
        self.addCleanup(home.stop)
        self.root = self.base/"shop"
        for name, text in {"shop/returns.py": CODE, "web/cart.js": "export const shipping = (total) => total > 50 ? 0 : 4.9;\n", "tests/test_returns.py": "LIMIT = 30\n", "link.json": '{"minutes": 75}\n'}.items():
            self.write(name, text)
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "Start")
        (self.base/"policy.md").write_text(POLICY)
        self.path = Path(onboard(self.root)["manifest"])
        add(self.path, self.base/"policy.md")
        sync(self.path)

    def write(self, name, text):
        (self.root/name).parent.mkdir(parents=True, exist_ok=True)
        (self.root/name).write_text(text, encoding="utf8")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *args], cwd=self.root, check=True, capture_output=True)

    def one(self, **change):
        got = linking.suggest(self.path, [{k: v for k, v in dict(LINK, **change).items() if v is not None}])[0]
        return got.get("reason") or got["status"]

    def approve(self, **more):
        session = Session(self.path, "Maya Okafor")
        view = session.view()
        card = next(c for c in view["proposals"] if c["section"].endswith("Refund window"))
        session.decide(dict(dict(id=card["id"], action="approve", field="refund_window", owner="Finance", until=view["until"], targets=[], tickets=[], links=[dict(id=x["id"]) for x in card["links"]], **{"from": view["today"]}), **more))
        sync(self.path)
        return json.loads(self.path.read_text())["rules"][-1]


class TestSuggest(Project):
    def test_sentences_with_a_number_are_listed_likely_rules_first(self):
        found = linking.sentences(self.path)["sentences"]
        self.assertEqual([s["quote"] for s in found], ["Customers must request a refund within 14 days.", "Orders above 50 euros are delivered for free.", "The link works for an hour and a quarter."])

    def test_only_an_honest_pair_is_stored(self):
        for change, reason in ((dict(quote="Customers must request a refund within 99 days.", sentence_number=99), "not in that source"), (dict(quote="Customers must request a refund within 14"), "whole sentence"),
                               (dict(sentence_number=30), "does not hold"), (dict(source="README"), "not in that source"), (dict(file="../policy.md"), "not part"), (dict(file="/etc/passwd"), "not part"),
                               (dict(file="tests/test_returns.py"), "not a test"), (dict(line=5), "not on that line"), (dict(code_number=31), "AgentNet reads 30 there"), (dict(approved_by="Maya"), "Give exactly"),
                               (dict(line="one"), "wrong type"), (dict(sentence_number=True), "wrong type"), (dict(line=None), "Give exactly"), (dict(line=9, code_number=7), "stands there twice"),
                               (dict(file="shop/missing.py"), "not part")):
            with self.subTest(change):
                self.assertIn(reason, self.one(**change))
        self.assertEqual(self.one(line="1", code_number="30", sentence_number="14"), "stored for a person")
        with closing(connect(self.path)) as db:
            row = linking.waiting(db, config(self.path))[0]
        self.assertEqual((row["at"], row["status"], row["page"], row["code"]["value"], row["code"]["unit"]), ("repo/shop/returns.py#REFUND_DAYS", "drift", dict(value=14, operator="<=", unit="day"), 30, "day"))
        self.assertNotIn("<", row["says"])
        self.assertNotIn("rules", [k for k, v in json.loads(self.path.read_text()).items() if v and k == "rules"])

    def test_the_second_of_two_is_lost_when_the_count_changes(self):
        both = "def check(size):\n    if size > 5:\n        return 1\n    if size > 30:\n        return 2\n"
        link = lambda: linking.measure(config(self.path), dict(at="repo/shop/size.py#check:size~2of2", operator=">", value=30, unit="", code_unit="", quote="x"))["status"]
        for text, expected in ((both, "match"), (both.replace("30", "31"), "drift"), (both+"    if size > 99:\n        return 3\n", "unknown")):
            self.write("shop/size.py", text)
            self.assertEqual(link(), expected)

    def test_an_agent_cannot_flood_or_repeat(self):
        self.write("shop/many.py", "".join(f"LIMIT_{i} = {i+100}\n" for i in range(30)))
        self.git("add", ".")
        sync(self.path)
        got = linking.suggest(self.path, [dict(LINK, file="shop/many.py", line=i+1, code_number=i+100) for i in range(5)])
        self.assertEqual([g["status"] for g in got].count("stored for a person"), linking.EACH)
        for bad in ([], [LINK]*21, "x", None):
            with self.assertRaises(ValueError):
                linking.suggest(self.path, bad)
        with closing(connect(self.path)) as db:
            row = linking.waiting(db, config(self.path))[0]
            linking.answer(db, row["id"], "wrong")
            db.commit()
        self.assertIn("already said", self.one(file="shop/many.py", line=row["line"], code_number=row["code"]["value"]))

    def test_an_agent_has_no_way_to_approve(self):
        self.one()
        with patch.dict(os.environ, {"CLAUDECODE": "1"}), redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            app.person()
        self.assertEqual(json.loads(self.path.read_text())["rules"], [])
        self.assertEqual(gate.check(self.path)["results"], [])


class TestApprove(Project):
    def test_from_a_suggestion_to_a_check_that_notices_changes(self):
        self.one()
        rule = self.approve()
        self.assertEqual(rule["checks"], [dict(at="repo/shop/returns.py#REFUND_DAYS", operator="<=", value=14, unit="day", code_unit="day", quote=LINK["quote"])])
        self.assertEqual(rule["targets"], ["repo/shop/returns.py#can_refund"])
        for code, result, words in ((CODE, "differs", None), (CODE.replace("30", "14"), "agrees", None), ("\n\n"+CODE.replace("30", "14"), "agrees", None), (CODE.replace("= 30", "= 15").replace("<=", "<"), "agrees", None),
                                    (CODE.replace("30", "14").replace("<=", "<"), "differs", None), (CODE.replace("REFUND_DAYS", "DAYS_TO_RETURN"), "not checked", "no longer there"),
                                    (CODE.replace("= 30", '= int(os.environ["DAYS"])'), "not checked", "no longer there"), ("def (", "not checked", "cannot be read")):
            with self.subTest(code[:60]):
                self.write("shop/returns.py", code)
                row = gate.check(self.path)["results"][0]
                self.assertEqual(row["result"], result)
                if words:
                    self.assertIn(words, row["reason"])
        (self.root/"shop/returns.py").unlink()
        self.assertEqual(gate.check(self.path)["results"][0]["result"], "not checked")

    def test_the_agent_hears_the_difference_and_the_page_change_pauses_it(self):
        self.one()
        self.approve()
        check = assist(self.path, "Change can_refund")["context"]["checks"][0]
        self.assertEqual((check["status"], check["required"], check["observed"]), ("drift", ["<=", 14], ["<=", 30]))
        (self.base/"policy.md").write_text(POLICY.replace("14 days", "21 days"))
        sync(self.path)
        row = gate.check(self.path)["results"][0]
        self.assertEqual((row["result"], "page changed" in row["reason"]), ("not checked", True))

    def test_a_number_can_be_added_to_an_approved_rule_and_the_rule_withdrawn(self):
        self.approve(links=[], anywhere=True)
        self.assertEqual(gate.check(self.path)["without_number"], ["refund_window"])
        self.one()
        session = Session(self.path, "Maya Okafor")
        number = session.view()["numbers"][0]
        self.assertEqual(number["rule"], "refund_window")
        session.link(dict(id=number["id"], answer="right"))
        sync(self.path)
        self.assertEqual(gate.check(self.path)["differs"], 1)
        with self.assertRaises(ValueError):
            session.link(dict(id=number["id"], answer="right"))
        session.withdraw(dict(source="policy", section="Money back > Refund window", name="refund_window"))
        sync(self.path)
        self.assertEqual(json.loads(self.path.read_text())["rules"], [])
        card = next(c for c in Session(self.path, "Maya Okafor").view()["proposals"] if c["field"] == "refund_window")
        self.assertEqual([x["status"] for x in card["links"]], ["drift"])

    def test_a_person_without_an_agent_finds_the_number(self):
        quote = "Customers must request a refund within 14 days."
        self.assertEqual(linking.likely(self.path, quote, 14)[0]["at"], "repo/shop/returns.py#REFUND_DAYS")
        self.assertEqual([x["value"] for x in linking.likely(self.path, quote, 14, "minutes")], [75])
        session = Session(self.path, "Maya Okafor")
        session.number(dict(source="policy", quote="The link works for an hour and a quarter.", sentence_number=1.25, file="link.json", line=1, code_number=75))
        card = next(c for c in session.view()["proposals"] if c["section"].endswith("Opening"))
        self.assertEqual((card["links"][0]["status"], card["links"][0]["who"]), ("match", "Maya Okafor"))

    def test_money_and_an_unstated_unit(self):
        self.one(quote="Orders above 50 euros are delivered for free.", sentence_number=50, file="web/cart.js", code_number=50)
        session = Session(self.path, "Maya Okafor")
        view = session.view()
        card = next(c for c in view["proposals"] if c["section"].endswith("Big orders"))
        self.assertEqual((card["links"][0]["status"], card["links"][0]["page"]["unit"]), ("match", "euro"))
        base = dict(id=card["id"], action="approve", field="free_delivery", owner="Shop", until=view["until"], targets=[], tickets=[], **{"from": view["today"]})
        for bad in ([dict(id="x")], [dict(id=card["links"][0]["id"], unit="parsec")], "x", [dict(id=card["links"][0]["id"], value=3)]):
            with self.assertRaises(ValueError):
                session.decide(dict(base, links=bad))
        session.decide(dict(base, links=[dict(id=card["links"][0]["id"], unit="cent")]))
        sync(self.path)
        row = gate.check(self.path)["results"][0]
        self.assertEqual((row["result"], row["code_unit"]), ("differs", "cent"))


class TestEdits(Project):
    def event(self, name="shop/returns.py", **more):
        return dict(dict(hook_event_name="PostToolUse", tool_name="Edit", tool_input=dict(file_path=str(self.root/name)), cwd=str(self.root)), **more)

    def test_an_edit_that_leaves_the_approved_number_is_reported_at_once(self):
        self.one()
        self.approve()
        said = gate.hook(self.event())
        self.assertEqual(said["decision"], "block")
        for words in ("refund_window", "30 days", "14 days", "Finance", "Do not change the rule"):
            self.assertIn(words, said["reason"])
        self.write("shop/returns.py", CODE.replace("30", "14"))
        self.assertIsNone(gate.hook(self.event()))
        self.write("shop/returns.py", CODE.replace("REFUND_DAYS", "WINDOW"))
        self.assertIn("link it again", gate.hook(self.event())["hookSpecificOutput"]["additionalContext"])
        for quiet in (self.event("web/cart.js"), self.event(hook_event_name="Stop"), dict(hook_event_name="PostToolUse"), self.event(tool_input=dict(file_path="/etc/hosts"))):
            self.assertIsNone(gate.hook(quiet))

    def test_the_command_never_stops_an_agent_by_its_own_trouble(self):
        for text in ("", "nope", "[]", "{}", json.dumps(self.event(tool_input=dict(file_path="/nope/x.py")))):
            out = io.StringIO()
            with self.subTest(text[:20]), patch("sys.stdin", io.StringIO(text)), redirect_stdout(out):
                self.assertEqual((main(["check", "--hook"]), out.getvalue()), (0, ""))

    def test_installing_keeps_other_settings(self):
        file = self.root/".claude"/"settings.local.json"
        file.parent.mkdir()
        mine = {"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "mine"}]}], "Stop": []}}
        file.write_text(json.dumps(mine))
        for _ in range(2):
            gate.install(self.root)
        groups = json.loads(file.read_text())["hooks"]["PostToolUse"]
        self.assertEqual([len(groups), groups[0]["hooks"][0]["command"], groups[1]["hooks"][0]["command"].endswith("check --hook")], [2, "mine", True])
        gate.install(self.root, remove=True)
        self.assertEqual(json.loads(file.read_text()), mine)
        file.write_text("{ broken")
        with self.assertRaises(ValueError):
            gate.install(self.root)
        self.assertEqual(file.read_text(), "{ broken")


class TestWords(Project):
    def run_cli(self, *args):
        class Screen(io.StringIO):
            def isatty(self):
                return True
        out = Screen()
        with redirect_stdout(out):
            code = main(["-p", str(self.root), *args])
        return code, out.getvalue()

    def test_every_command_speaks(self):
        (self.base/"more.md").write_text("# Other\n\n## Part\n\nAccounts must lock after 5 attempts.\n")
        self.assertIn("Added more: 2 sections", self.run_cli("add", str(self.base/"more.md"))[1])
        sync(self.path)
        self.assertIn("Link our rules to the code", self.run_cli("link")[1])
        self.assertIn("No rule is approved", self.run_cli("check")[1])
        self.one()
        self.approve()
        code, text = self.run_cli("check")
        self.assertEqual(code, 1)
        for words in ("DIFFERS      refund_window", "Approved: 14 days", "Code:     30 days   shop/returns.py line 1", "1 differs, 0 agree, 0 not checked."):
            self.assertIn(words, text)
        self.write("shop/returns.py", CODE.replace("30", "14"))
        self.assertEqual(self.run_cli("check")[0], 0)
        self.assertIn("Withdrew", "\n".join(say.withdraw(dict(withdrawn="x"))))


if __name__ == "__main__":
    unittest.main()
