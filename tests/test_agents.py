import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
from importlib.util import find_spec
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from agentnet import agents, connectors, live
from agentnet.cli import main
from agentnet.features import digest
from agentnet.onboard import onboard
from agentnet.store import connect, put, require_fresh, config, state, sync
from tests.test_collect import CONFLUENCE, Workspace as Connected

# Answers and exit codes follow Claude Code 2.1.358, Codex 0.180.0 and Copilot CLI 1.0.129.
FAKE = r'''#!%s
import json, os, sys
from pathlib import Path
client, (_, _, action, *rest) = Path(sys.argv[0]).name, sys.argv
file = Path(os.environ["HOME"])/(client+".json")
held = json.loads(file.read_text()) if file.exists() else {}
with open(os.environ["HOME"]+"/calls", "a") as log: log.write(client+" "+action+"\n")
if os.environ.get("FAKE_BROKEN") == client: sys.exit("boom")
if action == "get":
    node = held.get(rest[0])
    if node is None:
        print('No MCP server named "agentnet".' if client == "claude" else "Error: No MCP server named 'agentnet' found." if client == "codex" else 'Error: Server "agentnet" not found.', file=sys.stderr)
        sys.exit(1)
    if client == "claude":
        print("agentnet:\n  Scope: Local config\n  Type: stdio\n  Command: "+node[0]+"\n  Args: "+" ".join(node[1:])+"\n\nTo remove this server, run: x")
    elif client == "codex":
        print(json.dumps(dict(transport=dict(type="stdio", command=node[0], args=node[1:]))))
    else:
        print(json.dumps(dict(agentnet=dict(command=node[0], args=node[1:]))))
elif action == "add":
    split = rest.index("--")
    if rest[split-1] in held and client != "codex": sys.exit("already exists")
    if os.environ.get("FAKE_DEAF") != client: held[rest[split-1]] = rest[split+1:]
elif action == "remove":
    held.pop(rest[0], None)
file.write_text(json.dumps(held))
''' % sys.executable


def commit(root):
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "start"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class Home(unittest.TestCase):
    def setUp(self):
        hold = tempfile.TemporaryDirectory()
        self.addCleanup(hold.cleanup)
        base = Path(hold.name).resolve()
        self.home, self.bin, self.root = base/"home", base/"bin", base/"shop"
        for folder in (self.home, self.bin, self.root/"pkg"):
            folder.mkdir(parents=True)
        (self.root/"pkg"/"dispatch.py").write_text("def signal_delay(minutes):\n    return minutes >= 60\n")
        commit(self.root)
        git = str(Path(subprocess.check_output(["which", "git"], text=True).strip()).parent)
        self.env(HOME=str(self.home), PATH=os.pathsep.join([str(self.bin), git]))
        live._failed.clear()

    def env(self, **values):
        change = patch.dict(os.environ, values)
        change.start()
        self.addCleanup(change.stop)

    def install(self, *names):
        for name in names:
            (self.bin/name).write_text(FAKE)
            (self.bin/name).chmod(0o755)

    def held(self, name):
        file = self.home/(name+".json")
        return json.loads(file.read_text()) if file.exists() else {}

    def hold(self, name, *command):
        (self.home/(name+".json")).write_text(json.dumps(dict(agentnet=command, other=["x"])))


@unittest.skipIf(sys.platform == "win32", "The stand-in programs need a POSIX shell")
class TestManage(Home):
    def setUp(self):
        super().setUp()

        async def probe(root):
            return ["adaptive_context"]
        for change in (patch.object(agents, "probe", probe), patch.object(agents, "find_spec", lambda name: True)):
            change.start()
            self.addCleanup(change.stop)

    def states(self, action, *names, **more):
        return [a["status"] for a in agents.manage(action, names, self.root/"pkg", **more)["agents"]]

    def test_every_installed_agent_is_connected_in_one_step(self):
        self.install("claude", "codex", "copilot")
        self.assertEqual(self.states("status"), ["not connected"]*3)
        report = agents.manage("add", (), self.root/"pkg")
        self.assertEqual([(a["status"], a["applies_to"]) for a in report["agents"]],
                         [("connected", "this project"), ("connected", "all projects"), ("connected", "all projects")])
        self.assertFalse(report["failed"])
        for name in agents.NAMES:
            self.assertEqual(self.held(name), {"agentnet": agents.entry()})
        self.assertEqual(live.locate(self.root)[0], self.root)
        self.assertEqual(self.states("add"), ["already connected"]*3)
        self.assertEqual(self.states("status"), ["connected"]*3)
        self.assertEqual(self.states("remove"), ["removed"]*3)
        self.assertEqual(self.states("remove"), ["not connected"]*3)

    def test_only_installed_or_named_agents_are_touched(self):
        self.install("codex")
        self.assertEqual(self.states("add"), ["connected"])
        report = agents.manage("add", ["claude", "codex"], self.root)
        self.assertEqual([a["status"] for a in report["agents"]], ["failed", "already connected"])
        self.assertIn("Install Claude Code first", report["agents"][0]["reason"])
        self.assertTrue(report["failed"])

    def test_preview_runs_nothing(self):
        self.install("claude", "codex")
        report = agents.manage("add", (), self.root, preview=True)
        self.assertEqual(report["agents"][0]["command"], ["claude", "mcp", "add", "--scope", "local", "agentnet", "--", *agents.entry()])
        self.assertFalse((self.home/"calls").exists() or (self.home/".agentnet").exists())

    def test_an_older_entry_is_updated_and_a_foreign_one_is_kept(self):
        self.install("claude", "codex", "copilot")
        for name in agents.NAMES:
            self.hold(name, "/old/python", "-I", "/old/agentnet/stdio.py", "-c", "/x.json", "serve")
        self.assertEqual(self.states("status"), ["connected by another AgentNet installation"]*3)
        self.assertEqual(self.states("add"), ["updated"]*3)
        self.assertEqual(self.held("copilot"), {"agentnet": agents.entry(), "other": ["x"]})
        for name in agents.NAMES:
            self.hold(name, "node", "someone-else.js")
        for action in ("add", "remove"):
            self.assertEqual(self.states(action), ["failed"]*3)
            self.assertEqual(self.held("claude")["agentnet"], ["node", "someone-else.js"])
        self.assertEqual(self.states("status"), ["name used by another server"]*3)

    def test_one_broken_agent_does_not_stop_the_others(self):
        self.install("claude", "codex", "copilot")
        self.env(FAKE_BROKEN="claude", FAKE_DEAF="codex")
        report = agents.manage("add", (), self.root)["agents"]
        self.assertEqual([a["status"] for a in report], ["failed", "failed", "connected"])
        self.assertIn("did not save", report[1]["reason"])

    def test_no_agent_is_changed_when_the_server_cannot_start(self):
        self.install("codex")

        async def broken(root):
            raise ValueError("no tools")
        with patch.object(agents, "probe", broken), self.assertRaisesRegex(ValueError, "no agent was changed"):
            agents.manage("add", (), self.root)
        self.assertEqual(self.held("codex"), {})
        with patch.object(agents, "find_spec", lambda name: None), self.assertRaisesRegex(ValueError, "mcp"):
            agents.manage("add", (), self.root)
        (self.bin/"codex").unlink()
        with self.assertRaisesRegex(ValueError, "No supported agent"):
            agents.manage("add", (), self.root)

    def test_command_line(self):
        self.install("codex")
        for args, expected in ((["agents"], 0), (["agents", "add", "codex"], 0), (["agents", "add", "claude"], 3)):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["-p", str(self.root), *args]), expected)
            self.assertEqual(json.loads(out.getvalue())["project"], str(self.root))


class TestLocate(Home):
    def test_subfolders_worktrees_and_unknown_folders(self):
        self.assertIsNone(live.locate(self.root))
        path = Path(onboard(self.root)["manifest"])
        self.assertEqual(live.locate(self.root/"pkg"), (self.root, path, ""))
        self.assertIsNone(live.locate(self.home))
        tree = self.root.parent/"tree"
        subprocess.run(["git", "worktree", "add", "-q", str(tree)], cwd=self.root, check=True, capture_output=True)
        root, found, notice = live.locate(tree)
        self.assertEqual((root, found), (self.root, path))
        self.assertIn("linked worktree", notice)


class TestLocalRefresh(Home):
    def setUp(self):
        super().setUp()
        self.path = Path(onboard(self.root)["manifest"])

    def fresh(self):
        with closing(connect(self.path)) as db:
            return require_fresh(db, config(self.path))

    def edit(self, number):
        (self.root/"pkg"/"dispatch.py").write_text(f"def signal_delay(minutes):\n    return minutes >= {number}\n")

    def test_an_edit_is_read_before_the_next_answer(self):
        before = self.fresh()["snapshot"]
        self.edit(4500)
        with self.assertRaises(ValueError):
            self.fresh()
        live.ensure(self.path)
        self.assertNotEqual(self.fresh()["snapshot"], before)
        with patch.object(live, "sync") as again:
            live.ensure(self.path)
        again.assert_not_called()

    def test_waiting_agents_reuse_a_finished_refresh(self):
        self.edit(4500)
        sync(self.path, local=True)
        with patch("agentnet.store.gather", side_effect=AssertionError):
            self.assertEqual(sync(self.path, local=True)["changed"], 0)

    def test_an_index_from_another_version_is_read_again(self):
        with closing(connect(self.path)) as db:
            db.execute("DELETE FROM unit")
            # An older version writes its own mark for how it read the files, and no mark for who made the index.
            put(db, "made", None)
            put(db, "model", "an earlier version")
            db.commit()
            with self.assertRaisesRegex(ValueError, "Run agentnet sync once"):
                require_fresh(db, config(self.path))
        live.ensure(self.path)
        with closing(connect(self.path)) as db:
            require_fresh(db, config(self.path))
            self.assertGreater(db.execute("SELECT COUNT(*) FROM unit").fetchone()[0], 0)

    def test_a_failed_refresh_keeps_the_previous_index(self):
        before = self.fresh()
        self.edit(4500)
        with patch("agentnet.store.rebuild", side_effect=ValueError("broken")), patch.object(live.time, "sleep"), \
                self.assertRaisesRegex(ValueError, "broken"):
            live.ensure(self.path)
        with closing(connect(self.path)) as db:
            self.assertEqual((state(db)["ready"], state(db)["snapshot"]), (True, before["snapshot"]))
            self.assertTrue(db.execute("SELECT 1 FROM node").fetchone())

    def test_suspended_access_is_never_renewed(self):
        with closing(connect(self.path)) as db:
            put(db, "local_until", 0)
        self.edit(4500)
        with self.assertRaisesRegex(ValueError, "suspended"):
            live.ensure(self.path)

    def test_long_fetched_records_survive_exactly(self):
        document = json.loads(self.path.read_text())
        document["sources"] = [dict(id="SHOP-1", kind="ticket", provider="github", owner="a", repo="b", number=1)]
        self.path.write_text(json.dumps(document))
        text = "# Title\n\n"+"\n\n".join(f"## Part {i}\n\n"+"word "*120 for i in range(9))
        with patch.object(connectors, "fetch", return_value=(text, digest(text.encode()))):
            sync(self.path)
        before = self.fresh()
        self.edit(4500)
        try:
            sync(self.path, local=True)
        except ValueError as error:
            self.assertIn("read again", str(error))
        else:
            after = self.fresh()
            self.assertEqual((after["versions"]["src/SHOP-1"], after["expires"], after["synced"]),
                             (before["versions"]["src/SHOP-1"], before["expires"], before["synced"]))


class TestConnectedRefresh(Connected):
    def setUp(self):
        super().setUp()
        live._failed.clear()
        self.remote.pages = {"1": dict(title="Express SLA", body="<h2>Rule</h2><p>Express alerts trigger at 45 minutes.</p>")}
        self.save(CONFLUENCE)
        self.sync()

    def state(self):
        with closing(connect(self.path)) as db:
            return state(db)

    def edit(self):
        file = next((Path(config(self.path)["_root"])).glob("*.py"))
        file.write_text(file.read_text()+"\n# edited\n")

    def test_no_network_no_loss_and_no_extra_time(self):
        before = self.state()
        self.edit()
        self.remote.log.clear()
        with patch.dict(os.environ), patch.object(connectors, "request", side_effect=AssertionError("network")):
            os.environ.pop("TEST_AUTH", None)
            live.ensure(self.path)
        after = self.state()
        self.assertEqual(self.remote.log, [])
        self.assertNotEqual(after["snapshot"], before["snapshot"])
        for key in ("expires", "synced", "collections", "collected"):
            self.assertEqual(after[key], before[key], key)
        self.assertIn("src/DOCS-1", after["versions"])

    def expire(self):
        with closing(connect(self.path)) as db:
            put(db, "expires", time.time()-1)

    def test_expired_pages_are_not_dropped_when_a_credential_is_missing(self):
        self.expire()
        with patch.dict(os.environ), patch.object(live, "sync") as again:
            os.environ.pop("TEST_AUTH", None)
            with self.assertRaisesRegex(ValueError, "Ask the user to run"):
                live.ensure(self.path)
        again.assert_not_called()
        with closing(connect(self.path)) as db:
            self.assertTrue(db.execute("SELECT 1 FROM item").fetchone())

    def test_expired_pages_are_fetched_when_credentials_are_present(self):
        self.expire()
        with patch.dict(os.environ, TEST_AUTH="Bearer fixture"):
            with patch.object(live, "sync", side_effect=lambda path, **kw: sync(path, self.remote, **kw)) as again:
                live.ensure(self.path)
            self.assertEqual(again.call_count, 1)
            self.expire()
            with patch.object(live, "sync", side_effect=OSError) as again:
                for _ in range(3):
                    with self.assertRaisesRegex(ValueError, "out of date"):
                        live.ensure(self.path)
            # An outage must not add a slow request to every answer.
            self.assertEqual(again.call_count, 1)

    def test_a_changed_connection_needs_a_full_sync(self):
        self.save(dict(CONFLUENCE, limit=7))
        with self.assertRaisesRegex(ValueError, "read again"):
            sync(self.path, local=True)


@unittest.skipUnless(find_spec("mcp"), "Install the mcp extra")
class TestServer(Home):
    def use(self, folder, work):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def session():
            command, *args = agents.entry()
            async with asyncio.timeout(40), stdio_client(StdioServerParameters(command=command, args=args, cwd=folder)) as (r, w), ClientSession(r, w) as client:
                started = await client.initialize()
                return await work(client, started, (await client.list_tools()).tools)
        return asyncio.run(session())

    def test_the_project_is_found_from_the_folder(self):
        async def count(client, started, tools):
            return len(tools), started.instructions
        self.assertEqual(self.use(self.home, count), (0, None))
        self.assertEqual(self.use(self.root, count), (0, None))
        onboard(self.root)

        async def work(client, started, tools):
            self.assertIn("call adaptive_context once", started.instructions)
            self.assertEqual({t.name for t in tools}, {"adaptive_context", "find_context", "inspect_evidence", "change_impact", "link_rules"})
            # One tool stores a suggestion. None can approve.
            self.assertEqual([t.name for t in tools if not t.annotations.readOnlyHint], ["link_rules"])
            self.assertEqual(set(next(t for t in tools if t.name == "find_context").inputSchema["properties"]), {"query", "budget"})
            (self.root/"pkg"/"dispatch.py").write_text("def renamed_after_start(minutes):\n    return minutes >= 45\n")
            reply = await client.call_tool("find_context", dict(query="renamed_after_start"))
            self.assertFalse(reply.isError)
            return reply.content[0].text
        self.assertIn("minutes >= 45", self.use(self.root/"pkg", work))
        self.assertEqual(asyncio.run(agents.probe(self.root)), ["adaptive_context", "change_impact", "find_context", "inspect_evidence", "link_rules"])


if __name__ == "__main__":
    unittest.main()
