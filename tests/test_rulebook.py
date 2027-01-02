"""Approved rules in the repository: written for people, read from commits, and judged by the rules from before a change."""
import io
import json
import os
from contextlib import closing, redirect_stdout
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from agentnet import gate, linking, note, rulebook, say
from agentnet.adaptive import assist
from agentnet.cli import main
from agentnet.intake import add
from agentnet.onboard import onboard
from agentnet.review import Session, withdraw
from agentnet.store import config, connect, sync
from tests.test_linking import CODE, Project as Base, TestApprove

FILE = ".agentnet/rules/refund_window.md"
GOOD = CODE.replace("30", "14")


class Project(Base):
    approve = TestApprove.approve

    def setUp(self):
        super().setUp()
        self.write("shop/returns.py", GOOD)
        sync(self.path)
        self.assertEqual(self.one(code_number=14), "stored for a person")
        self.approve()

    def commit(self, text="Change"):
        self.git("add", "-A")
        self.git("commit", "-qm", text)

    def shared(self, **more):
        rulebook.share(self.path, "refund_window", **more)
        self.commit("Share the refund rule")

    def edit(self, old, new, file=FILE):
        text = (self.root/file).read_text("utf8")
        self.assertIn(old, text)
        self.write(file, text.replace(old, new))

    def change(self, head=None):
        return gate.change(self.root, "HEAD" if head is None else "HEAD~1", head)

    def kinds(self, head=None):
        return [r["result"] for r in self.change(head)["results"]]


class TestShare(Project):
    def test_a_file_that_people_can_read_and_agentnet_reads_back(self):
        self.shared()
        text = (self.root/FILE).read_text("utf8")
        self.assertTrue(text.startswith("# Refund window\n\nCustomers must request a refund within 14 days."))
        rule, reason = rulebook.read("refund_window", text)
        self.assertIsNone(reason)
        self.assertEqual((rule["owner"], rule["approved_by"], rule["checks"][0]["value"], rule["checks"][0]["at"]), ("Finance", "Maya Okafor", 14, "repo/shop/returns.py#REFUND_DAYS"))
        self.assertNotIn(str(self.base), text)

    def test_only_the_number_leaves_the_words_out(self):
        self.shared(private=True)
        text = (self.root/FILE).read_text("utf8")
        for words in ("Customers", "Gift cards", "Money back", "policy"):
            self.assertNotIn(words, text)
        self.assertIn("The approved number is 14 days.", text)
        self.write("shop/returns.py", CODE)
        self.assertEqual(self.kinds(), ["breaks"])

    def test_a_colleague_needs_no_access_to_the_page(self):
        self.shared()
        self.write("shop/returns.py", CODE)
        with patch.dict(os.environ, {"HOME": str(self.base/"other"), "USERPROFILE": str(self.base/"other")}):
            path = Path(onboard(self.root)["manifest"])
            told = assist(path, "Customers say refunds are too generous")
            self.assertIn("within 14 days", json.dumps(told))
            self.assertIn("drift", json.dumps(told))
            self.assertNotIn("For AgentNet", json.dumps(told))
            self.assertEqual(gate.check(path)["differs"], 1)

    def test_an_edit_that_nobody_committed_changes_no_rule(self):
        self.shared()
        self.write("shop/returns.py", CODE)
        self.edit("14", "30")
        found = gate.check(self.path)
        self.assertEqual((found["differs"], found["agrees"], found["not_committed"]), (1, 0, ["refund_window"]))
        self.assertIn("Not committed yet", "\n".join(say.check(found)))
        os.unlink(self.root/FILE)
        self.assertEqual(gate.check(self.path)["differs"], 1)
        self.write(".agentnet/rules/made_up.md", (rulebook.render(dict(config(self.path)["rules"][0], field="made_up"), "# Made up\n\nCustomers must request a refund within 14 days.", {})))
        self.assertNotIn("made_up", [r["field"] for r in config(self.path)["rules"]])

    def test_a_colleague_keeps_a_rule_after_an_uncommitted_edit(self):
        self.shared()
        with patch.dict(os.environ, {"HOME": str(self.base/"other"), "USERPROFILE": str(self.base/"other")}):
            path = Path(onboard(self.root)["manifest"])
            self.edit("14", "30")
            self.assertIn("within 14 days", json.dumps(assist(path, "Customers say refunds are too generous")))
            os.unlink(self.root/FILE)
            self.assertIn("within 14 days", json.dumps(assist(path, "Customers say refunds are too generous")))

    def test_a_number_and_its_sentence_belong_together(self):
        self.shared()
        self.edit('"value": 14', '"value": 30')
        rule, reason = rulebook.read("refund_window", (self.root/FILE).read_text("utf8"))
        self.assertIsNone(rule)
        self.assertIn("do not belong together", reason)

    def test_files_that_are_not_used(self):
        self.shared()
        good = (self.root/FILE).read_text("utf8")
        for name, old, new in (("traversal", "shop/returns.py#REFUND_DAYS", "../other/x.py#REFUND_DAYS"), ("absolute", "shop/returns.py#REFUND_DAYS", "/etc/x.py#A"), ("operator", '"<="', '"run"'),
                               ("date", '"from": "20', '"from": "xx'), ("owner", '"owner": "Finance"', '"owner": "Fin\\nance"'), ("format", '"format": 1', '"format": 2'),
                               ("secret", "Gift cards", "password = correct-horse-battery "), ("json", "{\n", "{{\n"), ("twice", "# Refund window", "# For AgentNet\n\n```json\n{}\n```\n\n# Refund window")):
            with self.subTest(name):
                self.assertIn(old, good)
                self.assertIsNone(rulebook.read("refund_window", good.replace(old, new, 1))[0])
        self.assertIsNone(rulebook.read("another_name", good)[0])
        self.assertIsNone(rulebook.read("refund_window", "")[0])

    def test_links_are_not_followed(self):
        self.shared()
        (self.base/"outside.md").write_text((self.root/FILE).read_text("utf8"))
        os.unlink(self.root/FILE)
        os.symlink(self.base/"outside.md", self.root/FILE)
        self.assertEqual(rulebook.load(self.root)[0], {})
        with self.assertRaisesRegex(ValueError, "linked"):
            rulebook.share(self.path, "refund_window")
        self.commit("Link")
        self.assertEqual(rulebook.committed(self.root)[0], {})

    def test_text_cannot_pose_as_the_part_for_agentnet(self):
        rule = config(self.path)["rules"][0]
        text = "## Refund window\n\nCustomers must request a refund within 14 days.\n\n# For AgentNet\n\n```json\n{\"format\": 1}\n```\n"
        rule, reason = rulebook.read("refund_window", rulebook.render(rule, text, {}))
        self.assertIsNone(reason)
        self.assertEqual(rule["checks"][0]["value"], 14)

    def test_a_secret_or_a_changed_page_is_not_written(self):
        (self.base/"policy.md").write_text("# Money back\n\n## Refund window\n\nCustomers must request a refund within 20 days.\n")
        sync(self.path)
        with self.assertRaisesRegex(ValueError, "page changed"):
            rulebook.share(self.path, "refund_window")
        self.assertFalse((self.root/FILE).exists())
        with self.assertRaisesRegex(ValueError, "No rule"):
            rulebook.share(self.path, "nothing_here")

    def test_a_project_that_leaves_dot_folders_out_gets_a_hint(self):
        self.assertNotIn("ignored", rulebook.share(self.path, "refund_window"))
        self.write(".gitignore", ".*\n")
        self.assertIn("git add -f "+FILE, "\n".join(say.share(rulebook.share(self.path, "refund_window"))))

    def test_stop_sharing_and_withdraw(self):
        self.shared()
        rulebook.unshare(self.path, "refund_window")
        self.assertFalse((self.root/FILE).exists())
        self.git("checkout", "-q", "--", ".")
        done = withdraw(self.path, "policy", "Money back > Refund window", "refund_window")
        self.assertEqual(done["file"], FILE)
        self.commit("Withdraw")
        self.assertEqual(config(self.path).get("rules"), [])

    def test_only_a_person_shares(self):
        out = io.StringIO()
        with patch.dict(os.environ, {"CLAUDECODE": "1"}), redirect_stdout(out), patch("sys.stderr", io.StringIO()) as err:
            self.assertNotEqual(main(["-p", str(self.root), "share", "refund_window"]), 0)
            self.assertIn("human step", err.getvalue())
        self.assertFalse((self.root/FILE).exists())


class TestChange(Project):
    def setUp(self):
        super().setUp()
        self.shared()

    def test_a_change_that_leaves_the_number(self):
        self.write("shop/returns.py", CODE)
        found = self.change()
        row = found["results"][0]
        self.assertEqual((row["result"], row["before"][1], row["observed"][1], row["line"]), ("breaks", 14, 30, 1))
        text = note.markdown(found)
        self.assertIn("| 14 days | 14 days | 30 days | `shop/returns.py:1` |", text)
        self.assertIn("does not replace review", text)
        self.assertEqual(note.annotations(found), ["::warning file=shop/returns.py,line=1,title=Business rule%3A Refund window::Approved 14 days by Maya Okafor. The code now says 30 days. Owner: Finance."])
        self.commit()
        self.assertEqual(self.change("HEAD")["results"][0]["result"], "breaks")
        self.write("shop/other.py", "X = 1\n")
        self.assertEqual(self.kinds(), ["still differs"])
        self.write("shop/returns.py", GOOD)
        self.assertEqual(self.kinds(), ["fixed"])

    def test_rule_and_code_in_one_change_are_judged_by_the_old_rule(self):
        self.write("shop/returns.py", CODE)
        self.edit("14", "30")
        found = self.change()
        self.assertEqual([r["result"] for r in found["results"]], ["breaks"])
        self.assertEqual(found["edited_rules"], [dict(rule="refund_window", change="edited", before=["14 days"], after=["30 days"])])
        self.assertIn("from 14 days to 30 days", note.markdown(found))
        self.assertIn("CODEOWNERS", note.markdown(found))

    def test_an_edited_rule_is_named_later_too(self):
        self.edit("14", "30")
        self.commit("Loosen the refund rule")
        self.write("shop/returns.py", CODE)
        found = self.change()
        self.assertEqual([r["result"] for r in found["results"]], ["fixed"])
        self.assertIn("Loosen the refund rule", note.markdown(found))

    def test_a_removed_or_broken_rule_file_is_named(self):
        self.edit('"format": 1', '"format": 9')
        self.assertEqual(self.change()["edited_rules"][0]["change"], "cannot be read")
        os.unlink(self.root/FILE)
        self.assertEqual(self.change()["edited_rules"], [dict(rule="refund_window", change="removed")])

    def test_a_number_that_is_gone_or_moved(self):
        self.write("shop/returns.py", GOOD.replace("REFUND_DAYS", "WINDOW"))
        self.assertEqual(self.kinds(), ["lost"])
        self.assertEqual(note.annotations(self.change()), [])
        self.write("shop/returns.py", GOOD)
        self.git("mv", "shop/returns.py", "shop/refunds.py")
        self.assertEqual(self.kinds(), ["agrees"])
        self.write("shop/refunds.py", CODE)
        self.git("add", "-A")
        row = self.change()["results"][0]
        self.assertEqual((row["result"], row["moved_from"]), ("breaks", "shop/returns.py"))
        self.git("rm", "-qf", "shop/refunds.py")
        self.assertEqual(self.kinds(), ["lost"])

    def test_the_same_change_gives_the_same_receipt(self):
        self.write("shop/returns.py", CODE)
        self.commit()
        first, again = self.change("HEAD"), self.change("HEAD")
        self.assertEqual(first, again)
        self.assertEqual(len(first["digest"]), 64)
        self.assertNotIn(str(self.base), json.dumps(first))

    def test_a_shortened_history_shows_no_false_edit(self):
        self.write("shop/returns.py", CODE)
        self.commit()
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://"+str(self.root), str(self.base/"short")], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.base/"short"), "fetch", "-q", "--depth", "2", "origin"], check=True, capture_output=True)
        found = gate.change(self.base/"short", "HEAD~1", "HEAD")
        self.assertEqual((found["short_history"], found["recent_rule_edits"], found["counts"]), (True, [], {"breaks": 1}))
        full = self.change("HEAD")
        self.assertEqual((len(full["recent_rule_edits"]), full["digest"]), (1, found["digest"]))

    def test_code_owners(self):
        for text, want in (("* @a", True), ("/.agentnet/ @a", True), (".agentnet/rules/ @a # all", True), ("/docs/ @a", False), ("* @a\n/.agentnet/", False), ("", False)):
            self.write("CODEOWNERS", text)
            self.assertEqual(gate.owners(self.root, None), want, text)

    def test_hostile_text_stays_text(self):
        found = self.change()
        row = dict(found["results"][0], result="breaks", title="x::error::y\n::set-output name=a::b", quote="</td><script>alert(1)</script> | @everyone [a](http://x.example) `c` \n# Title", owner="@team")
        text = note.markdown(dict(found, results=[row]))
        for bad in ("<script", "@everyone", "@team", "http://", "\n# Title"):
            self.assertNotIn(bad, text)
        self.assertEqual(len(note.annotations(dict(found, results=[row]))[0].splitlines()), 1)

    def test_a_build_server_needs_no_set_up(self):
        self.write("shop/returns.py", CODE)
        self.commit()
        md, receipt = self.base/"note.md", self.base/"receipt.json"
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)} | {"HOME": str(self.base/"empty")}
        call = [sys.executable, "-I", str(Path(rulebook.__file__).parent/"stdio.py"), "-p", str(self.root), "check", "--base", "HEAD~1", "--head", "HEAD", "--github", "--markdown", str(md), "--receipt", str(receipt)]
        done = subprocess.run(call, capture_output=True, text=True, env=env)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("::warning file=shop/returns.py", done.stdout)
        self.assertIn("## Business rules", md.read_text("utf8"))
        self.assertEqual(json.loads(receipt.read_text("utf8"))["counts"], {"breaks": 1})
        self.assertFalse((self.base/"empty"/".agentnet").exists())
        self.assertEqual(subprocess.run([*call, "--block"], capture_output=True, env=env).returncode, 1)

    def test_an_unknown_commit_or_an_option_is_refused(self):
        for bad in ("nothing", "--output=x", "HEAD:shop"):
            with self.assertRaisesRegex(ValueError, "does not know"):
                gate.change(self.root, bad)


class TestPages(Project):
    def test_linking_again_keeps_what_a_colleague_changed(self):
        self.shared()
        self.edit('"owner": "Finance"', '"owner": "Support"')
        self.commit("New owner")
        self.write("shop/returns.py", GOOD.replace("REFUND_DAYS", "WINDOW"))
        sync(self.path)
        self.assertEqual(self.one(code_number=14), "stored for a person")
        with closing(connect(self.path)) as db:
            waiting = linking.waiting(db, config(self.path))
        Session(self.path, "Maya Okafor").link(dict(id=waiting[0]["id"], answer="right"))
        rule, _ = rulebook.read("refund_window", (self.root/FILE).read_text("utf8"))
        self.assertEqual((rule["owner"], [c["at"] for c in rule["checks"]]), ("Support", ["repo/shop/returns.py#WINDOW"]))
        # It counts on this computer at once, and for the team after the commit.
        self.assertEqual(gate.check(self.path)["agrees"], 1)

    def test_what_if(self):
        self.write("shop/mail.py", "from shop.returns import can_refund\n\n\ndef refund_text(order):\n    return can_refund(3, order)\n\n\nREFUND_REMINDER_DAYS = 14\n")
        self.write("tests/test_mail.py", "from shop.mail import refund_text\n\n\ndef test_text():\n    assert refund_text(None)\n")
        self.git("add", ".")
        (self.base/"faq.md").write_text("# Help center\n\n## Returns\n\nYou can get a refund for 14 days after your request.\n")
        add(self.path, self.base/"faq.md")
        sync(self.path)
        found = rulebook.whatif(self.path, "refund_window", 21)
        self.assertEqual([(p["name"], p["change"]) for p in found["places"]], [("REFUND_DAYS", True)])
        self.assertEqual([x["name"] for x in found["functions"]], ["can_refund", "refund_text"])
        self.assertEqual([x["name"] for x in found["tests"]], ["test_text"])
        self.assertEqual([x["title"] for x in found["pages"]], ["Help center"])
        self.assertEqual([x["text"] for x in found["maybe"]], ["REFUND_REMINDER_DAYS = 14"])
        self.assertEqual(found["borders"], [20, 21, 22])
        self.assertIn("Nothing was changed", "\n".join(say.whatif(found)))
        for bad in (float("nan"), float("inf"), True, "3"):
            with self.assertRaises(ValueError):
                rulebook.whatif(self.path, "refund_window", bad)

    def test_the_rulebook_page(self):
        text = rulebook.page(self.path)
        self.assertIn("Customers must request a refund within 14 days.", text)
        self.assertIn("The code agrees", text)
        self.assertNotIn("@RULES@", text)
        self.assertNotIn(str(self.base), text)

    def test_the_rulebook_page_shows_text_as_text(self):
        raw = json.loads(self.path.read_text("utf8"))
        raw["rules"][0]["owner"] = "<img src=x onerror=alert(1)>@RULES@"
        self.path.write_text(json.dumps(raw))
        text = rulebook.page(self.path)
        self.assertNotIn("<img", text)
        self.assertIn("&lt;img", text)

    def test_a_number_that_moved_can_be_linked_again(self):
        self.write("shop/returns.py", GOOD.replace("REFUND_DAYS", "WINDOW"))
        sync(self.path)
        self.assertEqual(gate.check(self.path)["not_checked"], 1)
        self.assertEqual(self.one(code_number=14), "stored for a person")
        session = Session(self.path, "Maya Okafor")
        with closing(connect(self.path)) as db:
            waiting = linking.waiting(db, config(self.path))
        session.link(dict(id=waiting[0]["id"], answer="right"))
        found = gate.check(self.path)
        self.assertEqual([(r["result"], r["target"]) for r in found["results"]], [("agrees", "repo/shop/returns.py#WINDOW")])


del Base, TestApprove

if __name__ == "__main__":
    unittest.main()
