"""The first steps of a new user: installing, choosing the project and readable errors."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import socket
import sys
import unittest
from unittest.mock import patch

from agentnet import connectors
from agentnet.cli import main
from agentnet.onboard import onboard
from tests.test_agents import Home

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("agentnet_installer", ROOT/"install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class TestStart(Home):
    def run_in(self, folder, *args):
        out, err, before = io.StringIO(), io.StringIO(), os.getcwd()
        os.chdir(folder)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                return main(list(args)), out.getvalue(), err.getvalue()
        finally:
            os.chdir(before)

    def test_the_project_is_found_from_the_folder(self):
        code, _, err = self.run_in(self.root, "rules")
        self.assertEqual(code, 2)
        self.assertIn("agentnet onboard .", err)
        manifest = Path(onboard(self.root)["manifest"])
        policy = self.home/"policy.md"
        policy.write_text("# Policy\n\nOrders must ship within 2 days.\n")
        code, out, _ = self.run_in(self.root/"pkg", "add", str(policy))
        self.assertEqual((code, json.loads(manifest.read_text())["sources"][0]["id"]), (0, "policy"))
        self.assertEqual(self.run_in(self.root, "sync")[0], 0)
        self.assertEqual(json.loads(self.run_in(self.root, "rules")[1])["proposals"][0]["source"], "policy")
        # A project file in the current folder still wins, as it did before.
        (self.home/"agentnet.json").write_text(json.dumps(dict(root=str(self.root), sources=[], rules=[])))
        self.assertEqual(json.loads(self.run_in(self.home, "sync")[1])["changed"], json.loads(self.run_in(self.home, "sync")[1])["changed"]+1)

    def test_errors_say_what_to_do(self):
        onboard(self.root)
        self.env(SHOP_AUTH="Bearer sample")
        self.assertIn("No file found at", self.run_in(self.root, "add", "none.md")[2])
        self.assertIn("File not found", self.run_in(self.root, "-c", "none.json", "sync")[2])
        connect = ("connect", "github", "SHOP", "--owner", "a", "--repo", "b", "--auth-env", "SHOP_AUTH")
        for error, words in ((socket.gaierror(), "could not be reached"), (connectors.RemoteError(401), "token was not accepted"),
                             (connectors.RemoteError(403), "permissions"), (connectors.RemoteError(404), "Check the name")):
            with self.subTest(words), patch.object(connectors, "request", side_effect=error):
                code, _, err = self.run_in(self.root, *connect)
                self.assertEqual(code, 2)
                self.assertIn(words, err)

    @unittest.skipIf(sys.platform == "win32", "Links are not used on Windows")
    def test_the_command_is_linked_without_touching_other_programs(self):
        cli = self.home/".agentnet/runtime/1.7.0/bin/agentnet"
        cli.parent.mkdir(parents=True)
        cli.write_text("")
        own, common = self.home/".agentnet/bin", self.home/".local/bin"
        self.assertEqual(installer.link(cli), own)
        self.assertEqual(installer.link(cli), own)
        self.assertEqual((own/"agentnet").resolve(), cli.resolve())
        self.env(PATH=str(common))
        self.assertIsNone(installer.link(cli))
        (common/"agentnet").unlink()
        (common/"agentnet").write_text("someone else's program")
        self.assertEqual(installer.link(cli), cli.parent)
        self.assertEqual((common/"agentnet").read_text(), "someone else's program")

    def test_help_starts_with_the_basics(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            main(["--help"])
        self.assertLess(out.getvalue().index("agentnet review"), out.getvalue().index("all commands"))

    def test_guides_only_name_real_commands(self):
        out = io.StringIO()
        for page in ("README.md", "docs/start.md", "docs/connectors.md"):
            for name in set(re.findall(r"^agentnet ([a-z-]+)|`agentnet ([a-z-]+)", (ROOT/page).read_text(), re.M)):
                command = name[0] or name[1]
                with self.subTest(page=page, command=command), redirect_stdout(out), self.assertRaises(SystemExit) as stop:
                    main([command, "--help"])
                self.assertEqual(stop.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
