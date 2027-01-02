from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
import ssl
from pathlib import Path
import re
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from agentnet import collect, connectors
from agentnet.adaptive import assist
from agentnet.cli import main
from agentnet.connectors import RemoteError, RemoteList
from agentnet.engine import Engine
from agentnet.intake import connect_collection, listing
from agentnet.store import config, connect, put, state, sync

CLOUD = "11111111-2222-3333-4444-555555555555"
CONFLUENCE = dict(id="DOCS", provider="confluence", tenant="acme", space="ENG", auth_env="TEST_AUTH")
JIRA = dict(id="TRACK", provider="jira", tenant="acme", project="OPS", auth_env="TEST_AUTH")
GITHUB = dict(id="SHOP", provider="github", owner="acme", repo="shop", auth_env="TEST_AUTH")
GITLAB = dict(id="LAB", provider="gitlab", project="acme/lab", auth_env="TEST_AUTH")
GURU = dict(id="CARDS", provider="guru", collection="Operations", auth_env="TEST_AUTH")


def when(minutes=0):
    return (datetime(2026, 12, 1, tzinfo=timezone.utc)+timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Remote:
    """An in-memory provider set. Requests are logged and any path can be made to fail."""
    def __init__(self):
        self.pages, self.issues, self.pulls, self.cards, self.tickets = {}, {}, {}, {}, {}
        self.lab, self.merges, self.wikis = {}, {}, []
        self.log, self.fail, self.page_size, self.cut, self.hidden = [], {}, 250, None, False

    def __call__(self, host, path, headers):
        assert headers["Authorization"] == "Bearer fixture" and "fixture" not in path
        url = urlsplit(path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.log.append((host, url.path, q))
        for pattern, error in self.fail.items():
            if re.search(pattern, path):
                raise error
        route = {"api.github.com": self.github, "gitlab.com": self.gitlab, "api.getguru.com": self.guru}.get(host)
        if route:
            return route(url.path, q)
        assert host in ("acme.atlassian.net", "api.atlassian.com"), host
        tail = url.path.removeprefix(f"/ex/confluence/{CLOUD}").removeprefix(f"/ex/jira/{CLOUD}")
        return self.confluence(tail, q) if tail.startswith("/wiki") else self.jira(tail, q)

    def calls(self, text):
        return [x for x in self.log if text in x[1]]

    def confluence(self, path, q):
        if path.endswith("/spaces"):
            return dict(results=[dict(id="77", key=q["keys"])] if q["keys"] == "ENG" else [])
        meta = lambda k, p: dict(id=k, title=p["title"], version=dict(number=p.get("v", 1)), spaceId=p.get("space", "77"),
                                 status=p.get("status", "current"), _links=dict(webui=f"/spaces/ENG/pages/{k}"))
        if path.endswith("/spaces/77/pages"):
            live = [k for k, p in self.pages.items() if p.get("status", "current") == "current" and p.get("space", "77") == "77"]
            at = int(q.get("cursor", 0))
            rows, more = live[at:at+self.page_size], at+self.page_size < len(live)
            if self.cut is not None:
                rows, more = live[:self.cut], False
            # A hostile host in the link must never be contacted.
            link = {"next": f"https://evil.test/x?cursor={at+self.page_size}&limit=250"} if more else {}
            return dict(results=[meta(k, self.pages[k]) for k in rows], _links=link)
        k = path.rsplit("/", 1)[1]
        if k not in self.pages:
            raise RemoteError(404)
        return dict(meta(k, self.pages[k]), body=dict(storage=dict(value=self.pages[k]["body"])))

    def jira(self, path, q):
        shape = lambda k: dict(id="1"+k.split("-")[1], key=k, fields=dict(
            summary=self.tickets[k]["title"], updated=self.tickets[k]["at"], status=dict(name=self.tickets[k].get("status", "Open")),
            description=dict(type="doc", content=[dict(type="paragraph", content=[dict(type="text", text=self.tickets[k]["body"])])]),
            issuelinks=[dict(outwardIssue=dict(key=x)) for x in self.tickets[k].get("links", [])]))
        if path.endswith("/search/jql"):
            jql = q["jql"]
            keys = sorted(k for k, t in self.tickets.items() if "label" not in jql or t.get("label"))
            if match := re.match(r"key = (\S+)", jql):
                keys = [k for k in keys if k == match[1]]
            elif match := re.search(r"updated >= -(\d+)m", jql):
                edge = datetime.now(timezone.utc)-timedelta(minutes=int(match[1]))
                keys = [k for k in keys if collect.stamp(self.tickets[k]["at"]) >= edge]
            at = int(q.get("nextPageToken", 0))
            size = min(int(q["maxResults"]), 2)
            return dict(issues=[shape(k) for k in keys[at:at+size]], **({"nextPageToken": str(at+size)} if at+size < len(keys) else {}))
        if path.endswith("/project/OPS") and not self.hidden:
            return dict(id="1", key="OPS")
        number = path.rsplit("/", 1)[1]
        for k in self.tickets:
            if "1"+k.split("-")[1] == number:
                return shape(k)
        raise RemoteError(404)

    def timed(self, store, q, clock, build):
        rows = sorted((r for r in store.items() if r[1]["at"] >= q[clock]), key=lambda r: (r[1]["at"], r[0]))
        size, page = int(q["per_page"]), int(q["page"])
        return RemoteList(build(*r) for r in rows[(page-1)*size:page*size])

    def github(self, path, q):
        assert path.startswith("/repos/acme/shop/issues")
        both = self.issues | {k: dict(v, pull=True) for k, v in self.pulls.items()}
        shape = lambda n, r: dict(number=n, title=r["title"], body=r.get("body"), state=r.get("state", "open"), updated_at=r["at"],
                                  html_url=f"https://github.com/acme/shop/issues/{n}?private=1", **({"pull_request": {}} if r.get("pull") else {}))
        if path.endswith("/issues"):
            return self.timed(both, q, "since", shape)
        n = int(path.rsplit("/", 1)[1])
        if n not in both:
            raise RemoteError(410)
        return shape(n, both[n])

    def gitlab(self, path, q):
        assert path.startswith("/api/v4/projects/acme%2Flab/"), path
        shape = lambda n, r: dict(iid=n, title=r["title"], description=r.get("body"), state="opened", updated_at=r["at"])
        if path.endswith("/wikis"):
            return RemoteList(self.wikis)
        store = self.lab if "/issues" in path else self.merges
        if path.endswith(("/issues", "/merge_requests")):
            return self.timed(store, q, "updated_after", shape)
        n = int(path.rsplit("/", 1)[1])
        if n not in store:
            raise RemoteError(404)
        return shape(n, store[n])

    def guru(self, path, q):
        shape = lambda k, c: dict(id=k, preferredPhrase=c["title"], content=c["body"], lastModified=c["at"],
                                  verificationState=c.get("state", "TRUSTED"), collection=dict(id="c1", name=c.get("group", "Operations")))
        if path.endswith("/search/query"):
            keys, at = list(self.cards), int(q.get("token", 0))
            rows = RemoteList(shape(k, self.cards[k]) for k in keys[at:at+2])
            rows.following = str(at+2) if at+2 < len(keys) else None
            return rows
        k = path.rsplit("/", 1)[1]
        if k not in self.cards:
            raise RemoteError(404)
        return shape(k, self.cards[k])


class Workspace(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        environment = patch.dict(os.environ, {"TEST_AUTH": "Bearer fixture"})
        environment.start()
        self.addCleanup(environment.stop)
        self.base, self.remote = Path(hold.name), Remote()
        (self.base/"code").mkdir()
        (self.base/"code/dispatch.py").write_text("def signal_delay(minutes):\n    if minutes >= 60:\n        return True\n")
        self.path = self.base/"agentnet.json"

    def save(self, *collections, **extra):
        self.path.write_text(json.dumps(dict(dict(root="code", allow_folder=True, provider="hash", collections=list(collections)), **extra)))

    def sync(self):
        return sync(self.path, self.remote)

    def rows(self, sql, *args):
        with closing(connect(self.path)) as db:
            return [tuple(r) for r in db.execute(sql, args)]

    def ids(self):
        return {r[0][4:] for r in self.rows("SELECT DISTINCT origin FROM node WHERE origin LIKE 'src/%'")}

    def body(self, name):
        return self.rows("SELECT body FROM item WHERE id=?", name)[0][0]

    def age(self, **change):
        """Move a stored checkpoint into the past."""
        with closing(connect(self.path)) as db:
            marks = json.loads(db.execute("SELECT v FROM state WHERE k='collections'").fetchone()[0])
            for mark in marks.values():
                for k, seconds in change.items():
                    mark[k] -= seconds
            db.execute("UPDATE state SET v=? WHERE k='collections'", (json.dumps(marks),))


class TestProviders(Workspace):
    def test_confluence_space(self):
        self.remote.page_size = 2
        self.remote.pages = {str(n): dict(title=f"Page {n}", body=f"<p>Body {n}</p>") for n in range(1, 6)}
        self.remote.pages["1"] = dict(title="Express SLA", body='<h2>Rule</h2><p>Alert at <s>60</s> 45 minutes.</p>'
                                      '<ac:link><ri:page ri:content-title="Page 2"/></ac:link>'
                                      '<a href="https://acme.atlassian.net/wiki/spaces/ENG/pages/3/Page">three</a>')
        self.remote.pages["9"] = dict(title="Old", body="<p>x</p>", status="archived")
        self.save(CONFLUENCE)
        report = self.sync()["collections"]["DOCS"]
        self.assertEqual((report["status"], report["items"], report["added"]), ("ok", 5, 5))
        self.assertEqual(self.ids(), {f"DOCS-{n}" for n in range(1, 6)})
        self.assertIn("Alert at 45 minutes.", self.body("DOCS-1"))
        found = listing(self.path, "DOCS-1")
        self.assertEqual((found["url"], found["title"]), ("https://acme.atlassian.net/wiki/spaces/ENG/pages/1", "Express SLA"))
        self.assertEqual([s["section"] for s in found["sections"]], ["", "Rule"])
        self.assertEqual(self.rows("SELECT dst FROM edge WHERE src='src/DOCS-1' AND rel='links_to' ORDER BY dst"),
                         [("src/DOCS-2",), ("src/DOCS-3",)])
        # One edit reads one body.
        self.remote.log.clear()
        self.remote.pages["4"].update(body="<p>Edited</p>", v=2)
        report = self.sync()["collections"]["DOCS"]
        self.assertEqual((report["added"], report["changed"], report["removed"]), (0, 1, 0))
        self.assertEqual([x[1].rsplit("/", 1)[1] for x in self.remote.calls("/wiki/api/v2/pages/")], ["4"])
        # Deletion, archiving and a move to another space all leave the index at once.
        del self.remote.pages["4"]
        self.remote.pages["5"]["status"] = "archived"
        self.remote.pages["3"]["space"] = "88"
        self.assertEqual(self.sync()["collections"]["DOCS"]["removed"], 3)
        self.assertEqual(self.ids(), {"DOCS-1", "DOCS-2"})
        self.assertFalse(self.rows("SELECT 1 FROM ft WHERE ft MATCH 'edited'"))

    def test_short_confluence_listing_does_not_delete(self):
        self.remote.pages = {str(n): dict(title=f"P{n}", body="<p>x</p>") for n in range(6)}
        self.save(CONFLUENCE)
        self.sync()
        self.remote.cut = 2
        report = self.sync()["collections"]["DOCS"]
        self.assertEqual((report["status"], report["items"], report["unlisted"], report["removed"]), ("partial", 6, 4, 0))

    def test_scoped_tokens_use_the_gateway(self):
        self.remote.pages = {"1": dict(title="A", body="<p>x</p>")}
        self.remote.tickets = {"OPS-1": dict(title="T", body="b", at=when())}
        spec = lambda s: {k: v for k, v in dict(s, cloud_id=CLOUD).items() if k != "tenant"}
        self.save(spec(CONFLUENCE), spec(JIRA))
        self.assertEqual({c["status"] for c in self.sync()["collections"].values()}, {"ok"})
        self.assertEqual({x[0] for x in self.remote.log}, {"api.atlassian.com"})
        self.assertEqual(connectors.endpoint(dict(provider="confluence", cloud_id=CLOUD, page=4)),
                         ("api.atlassian.com", f"/ex/confluence/{CLOUD}/wiki/api/v2/pages/4?body-format=storage"))

    def test_jira_project(self):
        now = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
        self.remote.tickets = {f"OPS-{n}": dict(title=f"T{n}", body="Fix signal_delay", at=when(n)) for n in range(1, 6)}
        self.remote.tickets["OPS-1"]["links"] = ["OPS-2"]
        self.save(JIRA)
        self.assertEqual(self.sync()["collections"]["TRACK"]["items"], 5)
        self.assertEqual(self.body("OPS-1"), "OPS-1 T1\nStatus: Open\nFix signal_delay")
        edges = self.rows("SELECT rel,dst FROM edge WHERE src='src/OPS-1' ORDER BY rel")
        self.assertEqual(edges, [("links_to", "src/OPS-2"), ("names", "repo/dispatch.py:1#signal_delay")])
        self.remote.log.clear()
        self.remote.tickets["OPS-3"].update(status="Done", at=now())
        report = self.sync()["collections"]["TRACK"]
        self.assertEqual((report["full"], report["changed"], report["requests"]), (False, 1, 1))
        self.assertIn("Status: Done", self.body("OPS-3"))
        # Deletions wait for the daily comparison, which confirms each one.
        del self.remote.tickets["OPS-5"]
        self.assertEqual(self.sync()["collections"]["TRACK"]["items"], 5)
        self.age(full_at=90000)
        self.assertEqual(self.sync()["collections"]["TRACK"]["removed"], 1)

    def test_an_empty_jira_answer_is_checked(self):
        """Jira Cloud gives an anonymous, empty 200 for a wrong or expired token."""
        self.remote.tickets = {"OPS-1": dict(title="T", body="b", at=when())}
        self.save(JIRA)
        self.assertEqual(self.sync()["collections"]["TRACK"]["items"], 1)
        self.remote.hidden, self.remote.tickets = True, {}
        report = self.sync()["collections"]["TRACK"]
        self.assertEqual((report["status"], report["items"]), ("lost", 0))
        self.save()
        with self.assertRaisesRegex(ValueError, "404"):
            connect_collection(self.path, JIRA, getter=self.remote)

    def test_github_first_read_starts_after_the_ignored_window(self):
        """Measured on api.github.com: since earlier than 1970-01-01T08:00:00Z returns no items."""
        self.remote.issues = {1: dict(title="T", body="b", at=when())}
        self.save(GITHUB)
        self.sync()
        self.assertGreater(self.remote.calls("/issues")[0][2]["since"], "1970-01-02")

    def test_an_issue_that_leaves_the_filter_is_removed(self):
        self.remote.tickets = {f"OPS-{n}": dict(title="T", body="b", at=when(), label=True) for n in (1, 2)}
        self.save(dict(JIRA, jql="label = launch"))
        self.sync()
        self.remote.tickets["OPS-2"]["label"] = False
        self.age(full_at=90000)
        self.sync()
        self.assertEqual(self.ids(), {"OPS-1"})

    def test_github_repository_pages_by_time(self):
        # 130 issues, 70 of them sharing one timestamp across a page boundary.
        self.remote.issues = {n: dict(title=f"I{n}", body="text", at=when(0 if 20 < n <= 90 else n)) for n in range(1, 131)}
        self.remote.issues[1]["body"] = None
        self.remote.pulls = {200: dict(title="Fix", body="Fixes #7, see acme/other#8 and https://x.test/#9", at=when(500))}
        self.save(GITHUB)
        self.assertEqual(self.sync()["collections"]["SHOP"]["items"], 131)
        self.assertEqual(self.rows("SELECT kind,url FROM item WHERE id='SHOP-200'"),
                         [("change", "https://github.com/acme/shop/issues/200")])
        self.assertEqual(self.rows("SELECT dst FROM edge WHERE src='src/SHOP-200' AND rel='links_to'"), [("src/SHOP-7",)])
        self.assertEqual(self.body("SHOP-1"), "I1\nStatus: open")

    def test_gitlab_issues_merges_and_wikis(self):
        self.remote.lab = {3: dict(title="Issue", body="x", at=when())}
        self.remote.merges = {3: dict(title="Merge", body="Closes #3, after !3", at=when())}
        self.remote.wikis = [dict(slug="ops/on call", title="On call", content="Page Operations. See #3")]
        self.save(GITLAB)
        self.sync()
        self.assertEqual(self.ids(), {"LAB-3", "LAB-mr-3", "LAB-wiki-ops-on-call"})
        self.assertEqual(self.rows("SELECT src FROM edge WHERE rel='links_to' AND dst='src/LAB-3' ORDER BY src"),
                         [("src/LAB-mr-3",), ("src/LAB-wiki-ops-on-call",)])
        self.remote.wikis = []
        self.sync()
        self.assertEqual(self.ids(), {"LAB-3", "LAB-mr-3"})
        self.remote.fail["/wikis"] = RemoteError(403)
        self.assertEqual(self.sync()["collections"]["LAB"]["status"], "ok")
        self.assertEqual(collect.base(dict(GITLAB, host="git.acme.example"))[0], "git.acme.example")

    def test_guru_collection_and_verification(self):
        self.remote.cards = {f"k{n}": dict(title=f"C{n}", body="<p>Text</p>", at=when(), group="Operations" if n < 4 else "Other")
                             for n in range(6)}
        self.save(dict(GURU, kind="policy"))
        self.sync()
        self.assertEqual(self.ids(), {f"CARDS-k{n}" for n in range(4)})
        self.remote.cards["k1"]["state"] = "NEEDS_VERIFICATION"
        self.assertEqual(self.sync()["collections"]["CARDS"]["changed"], 1)
        self.assertIn("Verification: NEEDS_VERIFICATION", self.body("CARDS-k1"))
        self.assertEqual(listing(self.path, "CARDS-k1")["notes"], ["Guru does not show this card as verified"])


class TestFailure(Workspace):
    def setUp(self):
        super().setUp()
        self.remote.pages = {"1": dict(title="Express SLA", body="<p>Alert at 45 minutes.</p>")}
        self.remote.issues = {7: dict(title="Late", body="text", at=when())}
        self.save(CONFLUENCE, GITHUB)
        self.sync()

    def test_an_interrupted_first_read_continues_later(self):
        self.remote.pages = {str(n): dict(title=f"P{n}", body=f"<p>body {n}</p>") for n in range(40)}
        reads, allowed = [], [15]

        def limited(host, path, headers):
            if "/api/v2/pages/" in path:
                reads.append(path)
                if len(reads) > allowed[0]:
                    raise RemoteError(429)
            return self.remote(host, path, headers)
        counts = []
        for _ in range(6):
            report = sync(self.path, limited)["collections"]["DOCS"]
            counts.append(report["items"])
            if report["status"] == "ok":
                break
            self.assertEqual((report["status"], report["error"], report["removed"]), ("partial", "Remote HTTP 429", 0))
            self.assertEqual(report["pending"]+report["items"], 40)
            allowed[0] = len(reads)+15
        self.assertEqual(counts[-1], 40)
        self.assertEqual(counts, sorted(set(counts)))
        self.assertGreater(len(counts), 2)

    def test_one_outage_leaves_the_rest_working(self):
        self.remote.fail["/wiki/"] = RemoteError(503)
        self.remote.issues[8] = dict(title="New", body="text", at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        report = self.sync()["collections"]
        self.assertEqual((report["DOCS"]["status"], report["DOCS"]["error"], report["DOCS"]["items"]), ("stale", "Remote HTTP 503", 1))
        self.assertEqual((report["SHOP"]["status"], report["SHOP"]["added"]), ("ok", 1))
        self.assertIn("DOCS-1", self.ids())
        # An old copy is not served forever.
        self.age(synced=90000)
        self.assertEqual(self.sync()["collections"]["DOCS"]["status"], "failed")
        self.assertNotIn("DOCS-1", self.ids())
        self.remote.fail.clear()
        self.assertEqual(self.sync()["collections"]["DOCS"]["items"], 1)

    def test_lost_access_removes_data_but_a_rate_limit_does_not(self):
        for error, status, kept in ((RemoteError(403, True), "stale", True), (RemoteError(429), "stale", True),
                                    (TimeoutError("x"), "stale", True), (RemoteError(401), "lost", False)):
            with self.subTest(status=status, error=error):
                self.remote.fail["/wiki/"] = error
                self.assertEqual(self.sync()["collections"]["DOCS"]["status"], status)
                self.assertEqual("DOCS-1" in self.ids(), kept)
        for table in ("item", "node", "section", "ft"):
            column = "id" if table != "section" else "origin"
            self.assertFalse(self.rows(f"SELECT 1 FROM {table} WHERE {column} LIKE '%DOCS-1%'"), table)

    def test_page_restricted_between_listing_and_reading(self):
        self.remote.pages["1"]["v"] = 2
        self.remote.fail["/pages/1"] = RemoteError(403)
        self.assertEqual(self.sync()["collections"]["DOCS"]["removed"], 1)
        self.assertNotIn("DOCS-1", self.ids())

    def test_unsafe_items_are_set_aside(self):
        self.remote.pages |= {"2": dict(title="Setup", body="<p>password: hunter2hunter2</p>"), "3": dict(title="Big", body="<p>"+"x "*70000),
                              "4": dict(title="", body="<p></p>"), "5": dict(title="Good", body="<p>fine</p>")}
        report = self.sync()["collections"]["DOCS"]
        self.assertEqual(report["skipped"], dict(sensitive=["DOCS-2"], oversize=["DOCS-3"], empty=["DOCS-4"]))
        self.assertEqual(self.ids(), {"DOCS-1", "DOCS-5", "SHOP-7"})
        self.assertFalse(self.rows("SELECT 1 FROM item WHERE body LIKE '%hunter2%'"))
        # Known problems are not read again until the page changes.
        self.remote.log.clear()
        self.sync()
        self.assertEqual(self.remote.calls("/pages/"), [])
        # A page that becomes unsafe loses its earlier copy.
        self.remote.pages["5"] = dict(title="Good", body="<p>secret = abcdefghijk</p>", v=2)
        self.sync()
        self.assertNotIn("DOCS-5", self.ids())

    def test_limit_and_unexpected_shapes_do_not_damage_the_copy(self):
        self.remote.pages |= {str(n): dict(title="x", body="<p>x</p>") for n in range(2, 9)}
        self.save(dict(CONFLUENCE, limit=3), GITHUB)
        report = self.sync()["collections"]["DOCS"]
        self.assertEqual((report["status"], report["items"]), ("stale", 1))
        self.assertIn("more than 3 items", report["error"])
        self.save(CONFLUENCE, GITHUB)
        with patch.object(self.remote, "confluence", return_value=dict(unexpected=1)):
            self.assertIn("KeyError", self.sync()["collections"]["DOCS"]["error"])

    def test_new_credentials_or_parser_start_over(self):
        self.remote.log.clear()
        with patch.object(collect, "REVISION", 99):
            self.sync()
        self.assertEqual(len(self.remote.calls("/pages/1")), 1)
        with patch.dict(os.environ, {"TEST_AUTH": ""}):
            self.assertIn("Set TEST_AUTH", self.sync()["collections"]["DOCS"]["error"])

    def test_disconnecting_removes_everything(self):
        self.save(GITHUB)
        self.sync()
        self.assertEqual(self.ids(), {"SHOP-7"})
        self.save()
        self.sync()
        self.assertEqual(self.rows("SELECT COUNT(*) FROM item"), [(0,)])

    def test_readers_continue_while_a_sync_is_fetching(self):
        seen = []

        def slow(host, path, headers):
            seen.append(json.loads(Engine(self.path).query("search", "signal_delay"))["evidence"][0]["id"])
            return self.remote(host, path, headers)
        sync(self.path, slow)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {"repo/dispatch.py:1#signal_delay"})

    def test_a_second_sync_or_suspension_wins(self):
        from agentnet.access import manage
        for action in (self.sync, lambda: manage(self.path, suspend=True)):
            fired = []

            def racing(host, path, headers):
                if not fired:
                    fired.append(action())
                return self.remote(host, path, headers)
            with self.subTest(action=action), self.assertRaises(ValueError):
                sync(self.path, racing)
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.sync()

    def test_unchanged_sync_keeps_the_same_snapshot(self):
        first, second = self.sync(), self.sync()
        self.assertEqual((first["snapshot"], second["changed"], second["removed"]), (second["snapshot"], 0, 0))


class TestUse(Workspace):
    def setUp(self):
        super().setUp()
        self.remote.pages = {"1": dict(title="Express SLA", body="<h2>Rule</h2><p>Express alerts trigger at 45 minutes.</p><h2>Other</h2><p>x</p>")}
        self.remote.tickets = {"OPS-12": dict(title="Late alerts", body="Customers hear too late. Review signal_delay.", at=when()),
                               "OPS-13": dict(title="Other", body="Nothing", at=when())}
        self.policy = dict(CONFLUENCE, kind="policy")

    def govern(self):
        self.save(self.policy, JIRA)
        self.sync()
        sha = {s["section"]: s["sha256"] for s in listing(self.path, "DOCS-1")["sections"]}["Rule"]
        rule = dict(source="DOCS-1", section="Rule", tickets=["OPS-12"], owner="Operations", field="alert_time", sha256=sha, until="2035-01-01")
        self.save(self.policy, JIRA, rules=[dict(rule, **{"from": "2026-01-01"})])
        self.sync()

    def test_collected_records_never_govern_by_themselves(self):
        self.save(self.policy, JIRA)
        self.sync()
        reply = assist(self.path, "Fix OPS-12")
        self.assertEqual((reply["mode"], reply["status"]), ("discovery", "provisional"))
        core = reply["context"]
        self.assertIn("No reviewed rule", core["authority"])
        self.assertEqual((core["linked_ticket"]["id"], core["linked_ticket"]["reviewed"]), ("OPS-12", False))
        self.assertEqual(core["linked_ticket"]["url"], "https://acme.atlassian.net/browse/OPS-12")
        self.assertEqual(core["implementation"], ["repo/dispatch.py:1#signal_delay"])
        self.assertNotIn("prefix", reply)
        self.assertNotIn("45 minutes", json.dumps(reply))
        self.assertEqual(assist(self.path, "Fix OPS-12 and OPS-13")["status"], "clarify")
        self.assertEqual(assist(self.path, "Fix OPS-99")["status"], "clarify")

    def test_related_pages_are_named_without_their_text(self):
        self.save(self.policy, JIRA)
        self.sync()
        names = {s["title"] for s in assist(self.path, "Change when express alerts trigger")["context"].get("related_sources", [])}
        self.assertIn("Express SLA", names)

    def test_a_reviewed_rule_governs_a_collected_ticket(self):
        self.govern()
        reply = assist(self.path, "Fix OPS-12")
        self.assertEqual((reply["mode"], reply["status"]), ("policy", "inspect"))
        self.assertIn("45 minutes", reply["prefix"]["rules"]["alert_time"]["rule"])
        self.assertEqual(reply["context"]["evidence"][0]["id"], "repo/dispatch.py:1#signal_delay")
        # Someone edits the page. The rule pauses until it is reviewed again.
        self.remote.pages["1"].update(body="<h2>Rule</h2><p>Express alerts trigger at 50 minutes.</p>", v=2)
        self.sync()
        self.assertEqual(assist(self.path, "Fix OPS-12")["status"], "clarify")
        # So does losing the page.
        self.remote.pages.clear()
        self.sync()
        self.assertEqual(assist(self.path, "Fix OPS-12")["status"], "clarify")

    def test_rules_cannot_reach_outside_connected_pages(self):
        rule = dict(source="DOCS-1", tickets=["OPS-12"], owner="o", field="f", sha256="0"*64, until="2035-01-01")
        rule["from"] = "2026-01-01"
        for specs, change in (((CONFLUENCE, JIRA), dict(source="OPS-12")), ((CONFLUENCE, JIRA), dict(tickets=["ABC-1"])),
                              ((CONFLUENCE, JIRA), dict(source="OTHER-1")), ((GITHUB, JIRA), dict(source="SHOP-1"))):
            with self.subTest(change), self.assertRaises(ValueError):
                self.save(*specs, rules=[dict(rule, **change)])
                config(self.path)

    def test_an_explicit_record_wins(self):
        (self.base/"t.md").write_text("OPS-12 chosen by hand")
        self.save(JIRA, sources=[dict(id="OPS-12", kind="ticket", path="t.md")])
        self.sync()
        self.assertEqual(self.rows("SELECT body FROM node WHERE id='src/OPS-12'"), [("OPS-12 chosen by hand",)])

    def test_connect_previews_then_saves(self):
        self.save()
        before = self.path.read_bytes()
        reply = connect_collection(self.path, self.policy, preview=True, getter=self.remote)
        self.assertEqual((reply["items"], reply["kinds"], reply["added"]), (1, {"policy": 1}, False))
        self.assertEqual(self.path.read_bytes(), before)
        connect_collection(self.path, self.policy, getter=self.remote)
        self.assertEqual(json.loads(self.path.read_text())["collections"], [self.policy])
        with self.assertRaisesRegex(ValueError, "unique"):
            connect_collection(self.path, self.policy, getter=self.remote)
        self.remote.fail["."] = RemoteError(401)
        with self.assertRaisesRegex(ValueError, "401"):
            connect_collection(self.path, JIRA, getter=self.remote)
        self.assertEqual(len(json.loads(self.path.read_text())["collections"]), 1)

    def test_cli_and_status(self):
        self.save()
        out = io.StringIO()
        with patch.object(connectors, "request", self.remote), redirect_stdout(out):
            self.assertEqual(main(["-c", str(self.path), "connect", "jira", "TRACK", "--tenant", "acme", "--project", "OPS", "--auth-env", "TEST_AUTH"]), 0)
            self.assertEqual(main(["-c", str(self.path), "connections"]), 0)
            self.assertEqual(main(["-c", str(self.path), "sync"]), 0)
            self.assertEqual(main(["-c", str(self.path), "connect", "jira", "TRACK", "--tenant", "acme", "--project", "OPS", "--auth-env", "TEST_AUTH", "--check"]), 3)
            self.assertEqual(main(["-c", str(self.path), "connect", "jira", "--tenant", "acme", "--project", "OPS", "--auth-env", "TEST_AUTH"]), 2)
            self.assertEqual(main(["-c", str(self.path), "doctor", "NOPE"]), 2)
            self.assertEqual(main(["-c", str(self.path), "connections"]), 0)
        first, last = [json.loads(x)["collections"][0] for x in out.getvalue().splitlines() if '"ready"' in x]
        self.assertEqual((first["status"], last["status"], last["items"]), ("not synced", "ok", 2))
        self.assertNotIn("fixture", out.getvalue())

    def test_settings_are_validated(self):
        bad = [dict(JIRA, project="ops"), dict(JIRA, jql="a ORDER BY b"), dict(JIRA, tenant="evil.test/x"), dict(GITHUB, owner=".."),
               dict(GITHUB, id="a-b"), dict(GITHUB, typo=1), dict(GITLAB, host="localhost"), dict(GITLAB, host="a.test/x"),
               dict(GURU, auth_env=""), dict(CONFLUENCE, cloud_id="x"), dict(CONFLUENCE, kind="ticket"), dict(CONFLUENCE, limit=0),
               dict(CONFLUENCE, space=""), dict(id="X", provider="slack")]
        for spec in bad:
            with self.subTest(spec), self.assertRaises(ValueError):
                self.save(spec)
                config(self.path)
        for specs in ((JIRA, dict(JIRA, id="TWO")), (JIRA, dict(GITHUB, id="OPS")), (GITHUB, dict(GITLAB, id="shop"))):
            with self.assertRaises(ValueError):
                self.save(*specs)
                config(self.path)
        with self.assertRaisesRegex(ValueError, "single-user"):
            self.save(JIRA, permission_seconds=60)
            config(self.path)
        with self.assertRaisesRegex(ValueError, "private"):
            self.save(JIRA, intelligence=True)
            config(self.path)


class TestAddresses(Workspace):
    def test_an_address_links_records_of_different_services(self):
        self.save(CONFLUENCE, JIRA, GITHUB)
        self.remote.pages = {"77": dict(title="Returns", body="<p>Nothing here.</p>"), "78": dict(title="Other", body="<p>Nothing.</p>")}
        self.remote.tickets = {"OPS-1": dict(title="Fix returns", body="Read https://acme.atlassian.net/wiki/spaces/ENG/pages/77/A+new+title?focus=3#top, then start.", at=when(1))}
        self.remote.issues = {5: dict(title="Money back", body="As agreed in (https://acme.atlassian.net/browse/OPS-1). Not https://evil.test/wiki/spaces/ENG/pages/78", at=when(1))}
        self.remote.pulls = {}
        self.sync()
        found = {(a.split("@")[0], b.split("@")[0]) for a, b in self.rows("SELECT src,dst FROM link WHERE rel='links_to'")}
        self.assertEqual(found, {("src/OPS-1", "src/DOCS-77"), ("src/SHOP-5", "src/OPS-1")})


class TestTransport(unittest.TestCase):
    def reply(self, status=200, body="[]", **headers):
        names = {k.replace("_", "-").lower(): v for k, v in headers.items()}
        response = MagicMock(status=status)
        response.getheader.side_effect = lambda k: names.get(k.lower())
        response.read.return_value = body.encode()
        return response

    @patch("agentnet.connectors.time.sleep")
    @patch("agentnet.connectors.http.client.HTTPSConnection")
    def test_lists_tokens_and_limits(self, conn, sleep):
        answer = lambda r: setattr(conn.return_value.getresponse, "return_value", r)
        answer(self.reply(body='[{"id":1}]', Link='<https://evil.test/api?token=abc&x=1>; rel="next-page"'))
        rows = connectors.request("api.getguru.com", "/api/v1/search/query", {})
        self.assertEqual((rows, rows.following), ([{"id": 1}], "abc"))
        for args, limited in ((dict(status=403), False), (dict(status=403, Retry_After="60"), True),
                              (dict(status=403, X_RateLimit_Remaining="0"), True), (dict(status=429), True), (dict(status=404), False)):
            answer(self.reply(**args))
            with self.subTest(args), self.assertRaises(RemoteError) as caught:
                connectors.request("api.github.com", "/repos/a/b/issues", {})
            self.assertEqual((caught.exception.status, caught.exception.limited), (args["status"], limited))
        answer(self.reply(403, '{"message":"You have exceeded a secondary rate limit."}', X_RateLimit_Remaining="4000"))
        with self.assertRaises(RemoteError) as caught:
            connectors.request("api.github.com", "/repos/a/b/issues", {})
        self.assertEqual((caught.exception.limited, caught.exception.wait), (True, 60))
        answer(self.reply(body='{"issues":[]}', X_Seraph_LoginReason="AUTHENTICATED_FAILED"))
        with self.assertRaises(RemoteError) as caught:
            connectors.request("acme.atlassian.net", "/rest/api/3/search/jql", {})
        self.assertEqual(caught.exception.status, 401)
        conn.return_value.getresponse.side_effect = [ConnectionResetError(), self.reply(body="{}")]
        self.assertEqual(connectors.request("api.github.com", "/user", {}), {})
        conn.return_value.getresponse.side_effect = None
        with patch.dict(os.environ, {"https_proxy": "http://u:p@proxy.test:3128", "HTTPS_PROXY": "", "no_proxy": "", "NO_PROXY": ""}):
            answer(self.reply(body="{}"))
            connectors.request("api.github.com", "/user", {"Authorization": "Bearer x"})
        self.assertEqual(conn.call_args.args, ("proxy.test", 3128))
        host, _, sent = conn.return_value.set_tunnel.call_args.args
        self.assertEqual((host, "x" in str(sent.get("Authorization"))), ("api.github.com", False))
        answer(self.reply(body="[1]"))
        with self.assertRaises((TypeError, ValueError)):
            connectors.request("api.github.com", "/user", {})

    @patch("agentnet.connectors.time.sleep")
    @patch("agentnet.connectors.http.client.HTTPSConnection")
    def test_a_bad_certificate_is_not_blamed_on_the_token(self, conn, sleep):
        conn.return_value.request.side_effect = ssl.SSLCertVerificationError("self-signed certificate")
        with self.assertRaisesRegex(connectors.Notice, "SSL_CERT_FILE"):
            connectors.request("api.github.com", "/user", {})
        self.assertEqual(conn.return_value.request.call_count, 1)
        sleep.assert_not_called()

    @patch("agentnet.connectors.time.sleep")
    @patch("agentnet.connectors.http.client.HTTPSConnection")
    def test_waiting_is_limited_in_total(self, conn, sleep):
        conn.return_value.getresponse.side_effect = lambda: self.reply(429, Retry_After="40")
        with self.assertRaises(RemoteError):
            connectors.request("api.github.com", "/user", {})
        self.assertLess(sum(c.args[0] for c in sleep.call_args_list), 62)
        sleep.reset_mock()
        with patch.object(connectors, "PATIENCE", 8), self.assertRaises(RemoteError):
            connectors.request("api.github.com", "/user", {})
        sleep.assert_not_called()
        conn.return_value.getresponse.side_effect = lambda: self.reply(body="{}", X_Seraph_LoginReason="AUTHENTICATION_DENIED")
        with self.assertRaisesRegex(RemoteError, "401"):
            connectors.request("acme.atlassian.net", "/rest/api/3/myself", {})

    @patch("agentnet.connectors.http.client.HTTPSConnection")
    def test_only_a_plain_proxy_address_is_used(self, conn):
        for address, expected in {"proxy.corp:3128": ("proxy.corp", 3128), "http://proxy.corp": ("proxy.corp", 80)}.items():
            with self.subTest(address), patch.dict(os.environ, {"HTTPS_PROXY": address, "https_proxy": address, "NO_PROXY": "", "no_proxy": ""}):
                connectors.connection("api.github.com")
                self.assertEqual(conn.call_args.args, expected)
        for address in ("https://u:secret@proxy.corp", "socks5://u:secret@proxy.corp:9"):
            with self.subTest(address), patch.dict(os.environ, {"HTTPS_PROXY": address, "https_proxy": address, "NO_PROXY": "", "no_proxy": ""}):
                with self.assertRaises(ValueError) as caught:
                    connectors.connection("api.github.com")
                self.assertNotIn("secret", str(caught.exception))


class TestTokens(Workspace):
    def test_a_malformed_token_is_never_stored_or_shown(self):
        secret = "ghp_" + "Zq9"*12
        for value in (f"Basic {secret}\nABCD==", f"{secret}", f"Bearer {secret}\r", f"Bearer {secret} extra"):
            with self.subTest(value[:9]), patch.dict(os.environ, {"TEST_AUTH": value}):
                self.save(GITHUB)
                self.assertNotIn(secret, json.dumps(self.sync()))
                self.assertNotIn(secret, json.dumps(collect.status(self.path)))
                self.assertFalse(any(secret.encode() in f.read_bytes() for f in self.path.parent.rglob("*") if f.is_file()))

    def test_an_older_index_is_cleaned(self):
        secret = "Invalid header value b'Basic ghp_" + "Zq9"*12
        self.save(GITHUB)
        sync(self.path, self.remote)
        with closing(connect(self.path)) as db:
            held = state(db)["collected"]
            held["SHOP"]["error"] = secret
            put(db, "collected", held)
            db.commit()
        self.assertNotIn("ghp_", json.dumps(collect.status(self.path)))
        self.assertEqual(sync(self.path, self.remote)["replace_token"], ["SHOP"])
        self.assertFalse(any(b"ghp_" in f.read_bytes() for f in self.path.parent.rglob("*") if f.is_file()))

    def test_one_refused_check_removes_nothing(self):
        self.save(CONFLUENCE)
        self.remote.pages = {str(i): dict(title=f"P{i}", body=f"<p>text {i}</p>") for i in range(20)}
        sync(self.path, self.remote)
        self.remote.cut, self.remote.fail = 19, {r"/pages/19$": RemoteError(401)}
        sync(self.path, self.remote)
        found = collect.status(self.path)["collections"][0]
        self.assertEqual((found["status"], found["items"]), ("partial", 20))
        self.remote.cut, self.remote.fail = None, {r"/spaces": RemoteError(403)}
        sync(self.path, self.remote)
        found = collect.status(self.path)["collections"][0]
        self.assertEqual((found["status"], found["items"]), ("lost", 0))


if __name__ == "__main__":
    unittest.main()
