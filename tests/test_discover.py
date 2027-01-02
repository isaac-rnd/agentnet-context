import json
import os
import unittest
from unittest.mock import patch

from agentnet import connectors, discover, doctor
from agentnet.connectors import RemoteError
from tests.test_collect import CONFLUENCE, GITHUB, GITLAB, GURU, JIRA, Remote, when

AUTH = dict(auth_env="TEST_AUTH")
# Shapes follow each vendor's published schema. Two pages wherever the service pages its lists.
REPLIES = {
    "/wiki/api/v2/spaces?limit=250&status=current&cursor=two": dict(results=[dict(id="2", key="OPS", name="Operations")], _links={}),
    "/wiki/api/v2/spaces?limit=250&status=current": dict(results=[dict(id="1", key="ENG", name="Engineering")],
                                                          _links=dict(next="/wiki/api/v2/spaces?limit=250&cursor=two")),
    "/rest/api/3/project/search?maxResults=50&orderBy=key&startAt=1": dict(startAt=1, isLast=True, values=[dict(id="2", key="SHOP", name="Shop")]),
    "/rest/api/3/project/search?maxResults=50&orderBy=key": dict(startAt=0, isLast=False, values=[dict(id="1", key="OPS", name="Operations")]),
    "/user/repos?per_page=100&sort=pushed": [dict(full_name="acme/shop", name="shop", owner=dict(login="acme"), private=True, has_issues=True)],
    "/api/v4/projects?per_page=100&membership=true&simple=true&archived=false&order_by=last_activity_at": [
        dict(path_with_namespace="acme/lab", visibility="private")],
    "/api/v1/collections": [dict(id="c1", name="Operations")],
    "/2.0/user/workspaces?pagelen=100": dict(values=[dict(workspace=dict(slug="acme"))]),
    "/2.0/repositories/acme?pagelen=100&role=member&sort=-updated_on": dict(values=[dict(full_name="acme/shop", slug="shop", is_private=True)]),
    "/api/users.conversations?types=public_channel%2Cprivate_channel&exclude_archived=true&limit=200&cursor=n": dict(
        ok=True, channels=[dict(id="C2", name="ops", is_private=True)], response_metadata=dict(next_cursor="")),
    "/api/users.conversations?types=public_channel%2Cprivate_channel&exclude_archived=true&limit=200": dict(
        ok=True, channels=[dict(id="C1", name="eng")], response_metadata=dict(next_cursor="n")),
    "/v1.0/me/joinedTeams": dict(value=[dict(id="t1", displayName="Shop")]),
    "/v1.0/teams/t1/channels": dict(value=[dict(id="19:a@thread.tacv2", displayName="General", membershipType="standard")]),
    "/v1.0/sites?search=%2A": dict(value=[dict(id="a,b,c", displayName="Team site", webUrl="https://acme.sharepoint.com/sites/team")]),
}


def service(host, path, headers):
    assert headers["Authorization"] == "Bearer fixture" and "fixture" not in path
    return REPLIES[path]


@patch.dict(os.environ, {"TEST_AUTH": "Bearer fixture"})
class TestDiscover(unittest.TestCase):
    def test_team_spaces_come_before_personal_ones(self):
        reply = lambda host, path, headers: dict(results=[dict(key="~7120", name="Maya"), dict(key="ENG", name="Engineering")], _links={})
        rows, _ = discover.choices(dict(AUTH, provider="confluence", tenant="acme"), reply)
        self.assertEqual([(r["name"], r["detail"]) for r in rows], [("Engineering", "ENG"), ("Maya", "personal space")])

    def test_a_shortened_list_says_so(self):
        repo = lambda n, **more: dict(full_name=f"acme/r{n}", name=f"r{n}", owner=dict(login="acme"), **more)

        def many(host, path, headers):
            page = int(path.rpartition("&page=")[2]) if "&page=" in path else 1
            # Every other repository is hidden, so fewer rows than the limit are left.
            return [repo(page*100+i, has_issues=i % 2 == 0) for i in range(100)]
        rows, complete = discover.choices(dict(AUTH, provider="github"), many)
        self.assertEqual((len(rows), complete), (250, False))
        few = lambda host, path, headers: [repo(1), repo(2, has_issues=False)]
        self.assertEqual(discover.choices(dict(AUTH, provider="github"), few)[1], True)
        more = lambda host, path, headers: {"value": [dict(id="a", displayName="Team", webUrl="")], "@odata.nextLink": "https://graph.microsoft.com/next"}
        self.assertFalse(discover.choices(dict(AUTH, provider="sharepoint"), more)[1])

    def test_a_token_that_can_write_is_pointed_out(self):
        for scopes, expected in (("repo, read:org", True), ("read:org, read:user", False), ("", False)):
            def reply(host, path, headers, scopes=scopes):
                found = connectors.RemoteList([])
                found.facts = dict(scopes=scopes) if scopes else {}
                return found
            with self.subTest(scopes):
                report = doctor.examine(dict(AUTH, provider="github", owner="acme", repo="shop", id="A"), reply)
                self.assertEqual("can also change things (repo)" in report.get("warning", ""), expected)

    def test_every_service_offers_settings(self):
        expected = {
            "confluence": [dict(space="ENG"), dict(space="OPS")], "jira": [dict(project="OPS"), dict(project="SHOP")],
            "github": [dict(owner="acme", repo="shop")], "gitlab": [dict(project="acme/lab")], "guru": [dict(collection="c1")],
            "bitbucket": [dict(owner="acme", repo="shop")], "slack": [dict(channel="C1"), dict(channel="C2")],
            "teams": [dict(team="t1", channel="19:a@thread.tacv2")], "sharepoint": [dict(site="a,b,c")]}
        for provider, settings in expected.items():
            with self.subTest(provider):
                rows, complete = discover.choices(dict(AUTH, provider=provider, tenant="acme"), service)
                self.assertEqual(([r["settings"] for r in rows], complete), (settings, True))

    def test_a_repeated_page_ends_the_list(self):
        same = dict(results=[dict(key="A", name="A")], _links=dict(next="/x?cursor=same"))
        self.assertLessEqual(len(discover.choices(dict(AUTH, provider="confluence", tenant="acme"), lambda *_: same)[0]), 3)

    def test_slack_names_the_missing_scope(self):
        with self.assertRaisesRegex(ValueError, "missing_scope"):
            discover.choices(dict(AUTH, provider="slack"), lambda *_: dict(ok=False, error="missing_scope"))


class TestDoctor(unittest.TestCase):
    def run_all(self, spec, value="Bearer fixture", change=None):
        remote = Remote()
        remote.pages = {"5": dict(title="Secret plan", body="<p>Confidential words</p>")}
        remote.tickets = {"OPS-1": dict(title="Secret plan", body="Confidential words", at=when())}
        remote.issues = remote.lab = {1: dict(title="Secret plan", body="Confidential words", at=when())}
        remote.cards = {"k1": dict(title="Secret plan", body="Confidential words", at=when())}

        def call(host, path, headers):
            return REPLIES[path] if path in REPLIES and "keys=" not in path else remote(host, path, headers)
        with patch.dict(os.environ, {"TEST_AUTH": value}), patch.dict(doctor.SCHEME, {k: "Bearer" for k in doctor.SCHEME}):
            return doctor.examine(spec, change or call)

    def test_five_services_pass_and_the_report_is_shareable(self):
        for spec in (CONFLUENCE, JIRA, GITHUB, GITLAB, GURU):
            with self.subTest(spec["provider"]):
                report = self.run_all(spec)
                self.assertTrue(report["ok"], report)
                self.assertEqual([c["check"] for c in report["checks"]], ["token", "choices", "listing", "parsing", "second sync", "deletion"])
                text = json.dumps(report)
                for private in ("fixture", "Secret", "Confidential", "acme", "TEST_AUTH"):
                    self.assertNotIn(private, text)

    def test_failures_are_explained(self):
        for value in ("fixture", " Bearer fixture", "Bearer fixture\n", ""):
            self.assertEqual([c["result"] for c in self.run_all(GITHUB, value)["checks"]], ["failed"])

        def denied(*_):
            raise RemoteError(401)
        report = self.run_all(GITHUB, change=denied)
        self.assertFalse(report["ok"])
        self.assertIn("token was not accepted", report["checks"][-1]["detail"])
