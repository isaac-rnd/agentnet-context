import os
import unittest
from unittest.mock import patch

from agentnet.connectors import ROUTES, endpoint, fetch, request

CASES = {
    "github": (dict(owner="a",repo="b",number=4),"/issues/4",dict(title="Item",body="North")),
    "github_pr": (dict(owner="a",repo="b",number=4),"/pulls/4",dict(title="PR",body="North")),
    "gitlab": (dict(project=3,number=4),"/merge_requests/4",dict(description="North")),
    "bitbucket": (dict(owner="a",repo="b",number=4),"/pullrequests/4",dict(description="North")),
    "jira": (dict(tenant="test",issue="RET-1"),"/issue/RET-1",dict(key="RET-1",fields={
        "summary":"Request","description":{"content":[{"content":[{"text":"North"}]}]}})),
    "confluence": (dict(tenant="test",page=4),"/pages/4?body-format=storage",
                   {"title":"Rules","body":{"storage":{"value":"<b>North</b>"}}}),
    "teams": (dict(team="x",channel="c:",message=7),"/channels/c%3A/messages/7",
              {"body":{"content":"<div>North</div>"}}),
    "slack": (dict(channel="C1",ts="1.2"),"conversations.replies",
              {"ok":True,"messages":[{"text":"North"}]}),
    "sharepoint": (dict(site="a",list="l",item=7,fields=["Title"]),"/items/7?",
                   {"fields":{"Title":"North","Hidden":"Private"}}),
    "guru": (dict(card="a"),"/cards/a",dict(content="<div>North</div>"))
}


class TestConnectors(unittest.TestCase):
    @patch.dict(os.environ,{"TEST_AUTH":"Bearer fixture"})
    def test_all_shapes(self):
        self.assertEqual(CASES.keys(),ROUTES.keys())
        for name,(settings,check,result) in CASES.items():
            with self.subTest(name):
                def fake(host,path,headers):
                    self.assertIn(check,path)
                    self.assertEqual(headers["Authorization"],"Bearer fixture")
                    self.assertNotIn("fixture",path)
                    return result
                text, rev=fetch(dict(provider=name,auth_env="TEST_AUTH",**settings),fake)
                self.assertIn("North",text)
                self.assertNotIn("Private",text)
                self.assertNotIn("<",text)
                self.assertEqual(len(rev),64)

    @patch.dict(os.environ,{"TEST_AUTH":"Bearer fixture"})
    def test_slack_pages(self):
        spec=dict(provider="slack",auth_env="TEST_AUTH",channel="C1",ts="1")
        def fake(host,path,headers):
            if "cursor=two" in path:
                return {"ok":True,"messages":[{"text":"reply"}]}
            return {"ok":True,"messages":[{"text":"root"}],"response_metadata":{"next_cursor":"two"}}
        self.assertEqual(fetch(spec,fake)[0],"root\nreply")
        with self.assertRaises(ValueError):
            fetch(spec,lambda *_:{"ok":False})

    @patch.dict(os.environ,{"TEST_AUTH":"Bearer fixture"})
    def test_text_is_not_lost(self):
        teams=dict(provider="teams",auth_env="TEST_AUTH",team="x",channel="c",message=7)
        self.assertEqual(fetch(teams,lambda *_:{"body":{"contentType":"text","content":"if a<b then wait"}})[0],"if a<b then wait")
        item=dict(provider="sharepoint",auth_env="TEST_AUTH",site="a",list="l",item=7,fields=["Title","Notes"])
        self.assertEqual(fetch(item,lambda *_:{"fields":{"Title":"North"}})[0],"North")
        slack=dict(provider="slack",auth_env="TEST_AUTH",channel="C1",ts="1")
        with self.assertRaisesRegex(ValueError,"missing_scope"):
            fetch(slack,lambda *_:{"ok":False,"error":"missing_scope"})

    def test_endpoint_control(self):
        with self.assertRaises(ValueError):
            endpoint(dict(provider="jira",tenant="bad.example",issue="RET-1"))
        with self.assertRaises(ValueError):
            endpoint(dict(provider="github",owner="..",repo="x",number=4))

    @patch("agentnet.connectors.http.client.HTTPSConnection")
    @patch("agentnet.connectors.time.sleep")
    def test_rate_limit(self,sleep,conn):
        res=conn.return_value.getresponse.return_value
        res.status=429
        res.getheader.return_value="1"
        with self.assertRaises(ValueError):
            request("api.github.com","/test",{})
        self.assertEqual(sleep.call_count,2)
        self.assertEqual(conn.call_count,3)
        self.assertEqual(conn.return_value.request.call_args.args[0],"GET")

    @patch("agentnet.connectors.http.client.HTTPSConnection")
    def test_redirect_blocked(self,conn):
        conn.return_value.getresponse.return_value.status=302
        with self.assertRaises(ValueError):
            request("api.github.com","/test",{})
        self.assertEqual(conn.call_count,1)
