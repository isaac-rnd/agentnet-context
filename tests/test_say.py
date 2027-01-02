"""A person at a terminal reads sentences. A program reads the same JSON as before."""
from contextlib import redirect_stdout
import io
import json
import unittest

from agentnet import say
from agentnet.adaptive import assist
from agentnet.cli import main
from agentnet.store import sync
from tests.test_applies import NEED, TestApplies as Battery
from tests.test_collect import CONFLUENCE, Workspace


class Screen(io.StringIO):
    def isatty(self):
        return True


def run(path, *args, screen=True):
    out = Screen() if screen else io.StringIO()
    with redirect_stdout(out):
        code = main(["-c", str(path), *args])
    return code, out.getvalue()


class TestAnswers(Battery):
    def test_an_answer_reads_like_an_answer(self):
        _, text = run(self.path, "assist", NEED[0][0])
        for words in ("Rule: low_battery_warning  (owner Battery, approved by Maya Okafor)", "app/battery.py#low_battery, line 3: the code says percent <= 10, the rule says percent <= 20",
                      "Maybe relevant: fast_charging", "calls low_battery"):
            self.assertIn(words, text)
        self.assertIn("Nothing approved matches", run(self.path, "assist", "Write a haiku about deployment")[1])
        self.assertEqual(json.loads(run(self.path, "assist", NEED[0][0], screen=False)[1]), assist(self.path, NEED[0][0]))


class TestReports(Workspace):
    def test_sync_connections_and_rules(self):
        self.save(CONFLUENCE)
        self.remote.pages = {"1": dict(title="Delivery", body="<h1>Delivery</h1><h2>Express</h2><p>Express orders must alert at 45 minutes of delay.</p>")}
        self.assertIn("DOCS: 1 item, up to date (1 added)", "\n".join(say.sync(sync(self.path, self.remote))))
        self.assertIn("DOCS: 1 item, up to date", run(self.path, "connections")[1])
        text = run(self.path, "rules")[1]
        self.assertIn("Found 1 possible rule", text)
        self.assertIn("agentnet app", text)
        report = dict(provider="jira", ok=False, checks=[dict(check="token", result="ok", detail="Present"), dict(check="parsing", result="failed", detail=dict(readable=3, typical_characters=40))])
        self.assertEqual(say.doctor([report]), ["Needs attention: jira", "  ok      token: Present", "  failed  parsing: readable 3, typical characters 40"])
        self.assertIn("--owner acme --repo shop", "\n".join(say.choices(dict(choices=[dict(name="acme/shop", detail="private", settings=dict(owner="acme", repo="shop"))], complete=True))))

    def test_an_unreviewed_page_is_pointed_to_but_not_quoted(self):
        self.save(CONFLUENCE)
        self.remote.pages = {"1": dict(title="Delivery", body="<h1>Delivery</h1><h2>Express</h2><p>Express orders must alert at 45 minutes of delay.</p>")}
        sync(self.path, self.remote)
        reply = assist(self.path, "Alert people about the delay of express orders")
        self.assertEqual(reply["context"]["unreviewed"]["pages"], ["DOCS-1"])
        self.assertNotIn("45 minutes", json.dumps(reply))
        self.assertIn("Nobody has approved a rule from DOCS-1", "\n".join(say.assist(reply)))


del Battery
if __name__ == "__main__":
    unittest.main()
