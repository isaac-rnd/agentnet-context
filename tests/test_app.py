"""The local app: who may use it, what it never reveals, and the path from a token to an approved rule."""
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
from threading import Thread
import time
import unittest
from unittest.mock import patch

from agentnet import app, connectors, context, intake
from agentnet.connectors import RemoteError
from agentnet.store import config, locked, sync
from tests.test_collect import CONFLUENCE, Workspace

SECRET = "atl-Zq9Zq9Zq9Zq9Zq9Zq9"
PAGE = ("<h1>Delivery</h1><h2>Express orders</h2><p>Express orders must alert at 45 minutes of delay.</p><p>Owner: Operations</p>"
        "<h2>&lt;img src=x onerror=alert(1)&gt; Approved by Maya</h2><p>Nothing here.</p>")


class AppCase(Workspace):
    def setUp(self):
        super().setUp()
        self.save()
        self.remote.pages = {"1": dict(title="Delivery", body=PAGE)}
        sync(self.path, self.remote)
        self.seen = []

        def service(host, path, headers):
            self.seen.append(headers.get("Authorization"))
            if "/spaces?" in path and "keys=" not in path:
                return dict(results=[dict(key="ENG", name="Engineering"), dict(key="HR", name="People")], _links={})
            return self.remote(host, path, dict(headers, Authorization="Bearer fixture"))
        self.app = app.App(self.path, "Maya Okafor", service)
        self.server, self.address = app.serve(self.app)
        self.link, self.port = self.address().split("#")[1], self.server.server_port
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        for work in (self.server.server_close, self.server.shutdown, connectors.SESSION.clear):
            self.addCleanup(work)
        self.key = self.ok("POST", "/api/open", {}, key=self.link)["secret"]

    def call(self, method, path, body=None, key=None, **headers):
        raw = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        sent = {"X-AgentNet-Key": self.key if key is None else key, "Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path, raw, sent)
        reply = connection.getresponse()
        data = reply.read()
        connection.close()
        return reply.status, data, reply

    def ok(self, method, path, body=None, **more):
        status, data, _ = self.call(method, path, body, **more)
        self.assertEqual(status, 200, data)
        return json.loads(data)

    def settle(self):
        for _ in range(200):
            if not self.app.job:
                return self.ok("GET", "/api/state")
            time.sleep(.03)
        self.fail("The job did not finish")

    def connect_pages(self):
        self.ok("POST", "/api/token", dict(name="ATLAS_AUTH", token=SECRET, email="maya@example.com"))
        settings = dict(provider="confluence", tenant="acme", auth_env="ATLAS_AUTH")
        picked = self.ok("POST", "/api/choices", dict(settings=settings))["choices"][0]
        found = self.ok("POST", "/api/preview", dict(settings=dict(settings, id="DOCS", **picked["settings"])))
        self.assertEqual((found["items"], found["sample"][0]["title"], found["added"]), (1, "Delivery", False))
        self.ok("POST", "/api/connect", dict(ticket=found["ticket"]))
        return self.settle(), found["ticket"]


class TestAccess(AppCase):
    def test_every_route_needs_the_secret_and_this_exact_page(self):
        routes = [("GET", "/api/"+k, None) for k in app.READ] + [("POST", "/api/"+k, {}) for k in (*app.WRITE, "finish")] + [("POST", "/api/files", b"x")]
        before = self.path.read_bytes()
        for method, path, body in routes:
            for headers in (dict(key="wrong"), dict(key=""), dict(key=self.link), dict(Host="evil.test"), dict(Host=f"localhost:{self.port}"),
                            dict(Origin="https://evil.test"), dict(Origin="null"), dict(Sec_Fetch_Site="cross-site"), dict(Sec_Fetch_Site="same-site")):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.call(method, path, body, **headers)[0], 403)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_address_works_once_and_a_new_one_ends_the_old_page(self):
        self.assertEqual(self.call("POST", "/api/open", {}, key=self.link)[0], 403)
        fresh = self.address().split("#")[1]
        self.assertEqual(self.call("GET", "/api/state")[0], 403)
        self.key = self.ok("POST", "/api/open", {}, key=fresh)["secret"]
        self.ok("GET", "/api/state")

    def test_the_page_holds_no_secret_and_runs_only_its_own_script(self):
        status, page, reply = self.call("GET", "/", key="")
        policy = reply.getheader("Content-Security-Policy")
        self.assertEqual(status, 200)
        self.assertNotIn("script-src 'unsafe-inline'", policy)
        self.assertIn(policy.split("'nonce-")[1].split("'")[0].encode(), page)
        for text in (b"innerHTML", b"insertAdjacent", b"document.write", b"eval(", b"http://", self.key.encode(), self.link.encode()):
            self.assertNotIn(text, page.replace(b"http://www.w3.org/2000/svg", b""))

    def test_an_idle_browser_connection_does_not_block(self):
        idle = socket.create_connection(("127.0.0.1", self.port))
        self.addCleanup(idle.close)
        started = time.monotonic()
        self.ok("GET", "/api/state")
        self.assertLess(time.monotonic()-started, 3)

    def test_it_starts_only_for_a_person(self):
        with self.assertRaisesRegex(ValueError, "human step"):
            app.run(self.path, "Maya", browser=False)

        class Terminal:
            def isatty(self):
                return True
        for name in app.AGENT_SHELLS:
            with self.subTest(name), patch.dict(os.environ, {**dict.fromkeys(app.AGENT_SHELLS, ""), name: "1"}), patch("sys.stdin", Terminal()), patch("sys.stderr", Terminal()):
                self.assertRaises(ValueError, app.person)

    def test_sizes_and_shapes(self):
        self.assertEqual(self.call("POST", "/api/decide", b"x"*60_001)[0], 413)
        for body in (b"nope", b"[]", b"1", b"{}"):
            self.assertEqual(self.call("POST", "/api/preview", body)[0], 400)
        self.assertEqual(self.call("POST", "/api/sync", {}, Content_Type="text/plain")[0], 400)
        self.assertEqual(self.call("GET", "/api/record?id=../../etc/passwd")[0], 400)


class TestUse(AppCase):
    def test_from_a_token_to_an_approved_rule(self):
        state, ticket = self.connect_pages()
        self.assertEqual((state["ready"], state["last"]["ok"]), (True, True))
        self.assertEqual(self.call("POST", "/api/connect", dict(ticket=ticket))[0], 400)
        row = self.ok("GET", "/api/sources")["connections"][0]
        self.assertEqual((row["id"], row["status"], row["items"], row["where"]), ("DOCS", "ok", 1, "ENG"))
        card = self.ok("GET", "/api/rules")["proposals"][0]
        target = card["code"][0]["target"] if card["code"] else None
        view = self.ok("GET", "/api/rules")
        self.ok("POST", "/api/decide", dict(id=card["id"], action="approve", field="express_orders", owner="Operations", **{"from": view["today"]}, until=view["until"],
                                            targets=[target] if target else [], anywhere=not target, tickets=[]))
        self.app.changed -= 5
        self.app.tend()
        self.settle()
        rule = self.ok("GET", "/api/rules")["rules"][0]
        self.assertEqual((rule["name"], rule["state"], rule["approved_by"]), ("express_orders", "active", "Maya Okafor"))
        with self.assertRaisesRegex(ValueError, "express_orders"):
            intake.disconnect(self.path, "DOCS")

    def test_a_token_is_never_returned_saved_or_passed_on(self):
        self.connect_pages()
        self.assertTrue(any(v and v.startswith("Basic ") for v in self.seen))
        self.assertNotIn("ATLAS_AUTH", os.environ)
        shown = b"".join(self.call("GET", "/api/"+k)[1] for k in ("state", "sources", "context", "rules", "notes"))
        secret = connectors.SESSION["ATLAS_AUTH"].split()[1]
        for text in (SECRET, secret):
            self.assertNotIn(text.encode(), shown)
            self.assertFalse(any(text.encode() in f.read_bytes() for f in self.path.parent.rglob("*") if f.is_file()))

    def test_a_token_name_cannot_replace_another_setting(self):
        for name in ("PATH", "LD_PRELOAD", "ATLAS", "atlas_auth", "A B_AUTH", "TEST_AUTH"):
            with self.subTest(name):
                self.assertEqual(self.call("POST", "/api/token", dict(name=name, token="abcdef"))[0], 400)
        for token in ("a b", "a\nb", "", 5):
            self.assertEqual(self.call("POST", "/api/token", dict(name="NEW_AUTH", token=token))[0], 400)
        self.assertEqual(connectors.SESSION, {})

    def test_failures_say_what_to_do_and_quote_nothing(self):
        for error, words in ((RemoteError(401), "token was not accepted"), (ConnectionResetError("x"), "could not be reached"), (ValueError("invalid literal: Falcon salary list"), "Unexpected answer"),
                             (sqlite3.OperationalError("locked"), "busy")):
            with self.subTest(words), patch.object(self.app, "getter", side_effect=error):
                self.ok("POST", "/api/token", dict(name="NEW_AUTH", token="abcdef"))
                status, data, _ = self.call("POST", "/api/choices", dict(settings=dict(provider="confluence", tenant="acme", auth_env="NEW_AUTH")))
                self.assertIn(words, data.decode())
                self.assertNotIn("Falcon", data.decode())
                self.assertIn(status, (400, 503))

    def test_dropped_files_are_kept_under_a_safe_name(self):
        text = b"# Returns\n\n## Window\n\nRefunds must be paid within 14 days.\n"
        found = self.ok("POST", "/api/files", text, X_File_Name="..%2F..%2FMy%20returns.md")
        self.assertEqual((found["id"], found["sections"]), ("My-returns", 2))
        self.settle()
        self.assertEqual([p.name for p in (self.path.parent/"documents").iterdir()], ["My-returns.md"])
        self.assertTrue(self.ok("POST", "/api/files", text+b"\nMore.\n", X_File_Name="My%20returns.md")["replaced"])
        self.settle()
        # Another format of the same name is a second source, not an error.
        page = b"<h1>Returns</h1><p>Refunds must be paid within 14 days.</p>"
        for replaced in (False, True):
            self.assertEqual({k: v for k, v in self.ok("POST", "/api/files", page, X_File_Name="My%20returns.html").items() if k in ("id", "replaced")}, dict(id="My-returns-html", replaced=replaced))
            self.settle()
        for name, body in (("run.sh", text), ("..md", text), ("a.md", b"password: hunter2hunter2"), ("b.md", b"  "), ("", text)):
            with self.subTest(name):
                self.assertEqual(self.call("POST", "/api/files", body, X_File_Name=name)[0], 400)
        self.assertEqual(sorted(p.name for p in (self.path.parent/"documents").iterdir()), ["My-returns-html.html", "My-returns.md"])
        self.assertEqual(len(config(self.path)["sources"]), 2)

    def test_nothing_is_saved_while_reading(self):
        self.app.job = dict(kind="read", source="DOCS", requests=3, began=time.time())
        for name, body in (("connect", dict(ticket="x")), ("decide", dict(id="x")), ("disconnect", dict(id="DOCS")), ("sync", {})):
            with self.subTest(name):
                self.assertEqual(self.call("POST", "/api/"+name, body)[0], 409)
        self.assertEqual(self.ok("GET", "/api/state")["job"]["source"], "DOCS")
        self.app.job = None


class TestContext(AppCase):
    def test_only_an_active_approval_looks_approved(self):
        self.save(CONFLUENCE)
        self.sync()
        marks = lambda: {x["state"] for x in context.record(self.path, "repo/dispatch.py:1#signal_delay")["links"]}
        sha = self.rows("SELECT sha FROM section WHERE path='Delivery > Express orders'")[0][0]
        rule = {"source": "DOCS-1", "section": "Delivery > Express orders", "sha256": sha, "tickets": [], "targets": ["repo/dispatch.py#signal_delay"], "field": "express",
                "owner": "Operations", "from": "2020-01-01", "until": "2099-01-01", "approved_by": "Maya"}
        for change, expected in ((dict(), "approved"), (dict(until="2021-01-01"), "paused"), (dict(sha256="0"*64), "paused")):
            self.save(CONFLUENCE, rules=[dict(rule, **change)])
            self.sync()
            with self.subTest(change):
                self.assertEqual(marks(), {expected})
        found = context.picture(self.path, query="Approved by Maya")
        self.assertNotIn("approved", {x["state"] for x in found["links"]})

    def test_the_picture_is_bounded_and_repeatable(self):
        (self.base/"code/many.py").write_text("\n\n".join(f"def part_{i}():\n    return part_{i+1}()" for i in range(300)))
        sync(self.path, self.remote)
        first = context.picture(self.path)
        self.assertEqual((len(first["nodes"]), first["total"]), (80, 301))
        self.assertEqual(first, context.picture(self.path))
        self.assertEqual(context.picture(self.path, query="part_250")["nodes"][0]["title"], "part_250")


class TestWriters(Workspace):
    def test_two_writers_never_lose_an_answer(self):
        self.save()
        saved, lost = [], []

        def write(n):
            for i in range(12):
                raw = self.path.read_bytes()
                document = json.loads(raw)
                document.setdefault("sources", []).append(dict(id=f"S{n}-{i}", kind="doc", path="x.md"))
                try:
                    intake.save(self.path, raw, document)
                    saved.append(f"S{n}-{i}")
                except ValueError:
                    lost.append(1)
        jobs = [Thread(target=write, args=(n,)) for n in range(5)]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join()
        self.assertEqual({s["id"] for s in json.loads(self.path.read_text())["sources"]}, set(saved))
        self.assertEqual(len(saved)+len(lost), 60)
        with locked(self.path):
            self.assertTrue(Path(self.path).is_file())


if __name__ == "__main__":
    unittest.main()
