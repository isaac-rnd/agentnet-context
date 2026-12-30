"""Exercise the same source-unit and continuation IDs used by the index."""
import unittest

from agentnet.scan import edges, parse, split_text


def source(path, text):
    origin = "repo/" + path
    for kind, name, line, content in parse(origin, text):
        base = f"{origin}:{line}#{name}"
        for i, chunk in enumerate(split_text(content)):
            key = f"{base}/{i}~part" if i else base
            yield key, kind, name, chunk, origin


def graph(files):
    return edges([row for path, text in files.items() for row in source(path, text)])


class TestInference(unittest.TestCase):
    def test_explicit_imports_and_same_file(self):
        files = {
            "pkg/eu.py": "def check(): pass\ndef apply(): check()",
            "pkg/us.py": "def check(): pass",
            "pkg/test_client.py": (
                "from .eu import check as validate\n"
                "import pkg.us as us\n"
                "def test_eu(): validate()\n"
                "async def test_us(): us.check()\n"
                "def test_unknown(): check()\n"
                "def test_local():\n    from . import eu\n    eu.check()"),
            "guide.md": "The check function is useful.",
        }
        eu, us = "repo/pkg/eu.py:1#check", "repo/pkg/us.py:1#check"
        self.assertEqual(graph(files), [
            ("repo/pkg/eu.py:2#apply", "possible_call", eu),
            ("repo/pkg/test_client.py:3#test_eu", "possible_call", eu),
            ("repo/pkg/test_client.py:4#test_us", "possible_call", us),
            ("repo/pkg/test_client.py:6#test_local", "possible_call", eu),
        ])

    def test_ambiguous_module_and_duplicate_declaration(self):
        files = {"src/lib.py": "def find(): pass", "lib.py": "def find(): pass",
                 "client.py": "from lib import find\ndef run(): find()"}
        self.assertEqual(graph(files), [])
        del files["lib.py"]
        self.assertEqual(graph(files), [
            ("repo/client.py:2#run", "possible_call", "repo/src/lib.py:1#find")])
        files["src/lib.py"] += "\ndef find(): pass"
        self.assertEqual(graph(files), [])

    def test_no_phantom_python_calls(self):
        self.assertEqual(graph({
            "lib.py": "def check(): pass",
            "client.py": (
                "from lib import check\n"
                "def prose(): return 'check()'  # check()\n"
                "def method(obj): obj.check()\n"
                "def shadow(check): check()\n"
                "def rebound():\n    check = factory()\n    check()\n"
                "def external():\n    from elsewhere import check\n    check()\n"),
            "broken.py": "check(\n",
            "other.py": "from lib import *\ndef run(): check()",
        }), [])

    def test_config_reference_requires_unique_literal(self):
        for path, value in [("app.toml", "WINDOW_DAYS = 30"),
                            ("app.properties", "WINDOW_DAYS=30"),
                            ("app.yml", "WINDOW_DAYS: 30")]:
            with self.subTest(path=path):
                files = {
                    path: value,
                    "client.py": (
                        "import os as system\nfrom os import getenv as read\n"
                        "def direct(): return read('WINDOW_DAYS')\n"
                        "def member(): return system.environ['WINDOW_DAYS']\n"
                        "def getter(): return system.environ.get('WINDOW_DAYS')\n"
                        "def dynamic(key): return read(key)\n"
                        "def shadow(read): return read('WINDOW_DAYS')\n"
                        "def string(): return 'WINDOW_DAYS'\n"),
                }
                self.assertEqual(graph(files), [
                    (f"repo/client.py:{line}#{name}", "reads_config_key", f"repo/{path}:1#{path}")
                    for line, name in enumerate(("direct", "member", "getter"), 3)])
                files["other.yaml"] = "WINDOW_DAYS: 10"
                self.assertEqual(graph(files), [])

    def test_nested_toml_key_after_chunk_boundary(self):
        files = {
            "app.toml": "[unrelated]\n" + "# filler\n" * 300 + "WINDOW_DAYS = 30",
            "client.py": "import os\ndef run(): return os.getenv('WINDOW_DAYS')",
        }
        self.assertEqual(graph(files), [
            ("repo/app.toml:1#app.toml/1~part", "part_of", "repo/app.toml:1#app.toml")])

    def test_reassigned_export_is_not_a_call_target(self):
        self.assertEqual(graph({
            "lib.py": "def check(): pass\ncheck = factory()",
            "app.py": "from lib import check\ndef run(): check()",
        }), [])

    def test_git_file_scope_and_continuations(self):
        ticket = ("src/RET-1", "ticket", "RET-1", "Approve", "src/RET-1")
        change = ("git/a:1#a", "change", "a", "Update\nrepo/RET-1.md\nrepo/test_rules.py", "git/a")
        nodes = [ticket, change, *source("RET-1.md", "Documentation"),
                 *source("test_rules.py", "def test_rules(): pass")]
        self.assertEqual(edges(nodes), [
            (change[0], "changed_file_containing", "repo/RET-1.md:1#RET-1.md"),
            (change[0], "changed_file_containing", "repo/test_rules.py:1#test_rules")])

    def test_long_function_uses_first_node(self):
        files = {"lib.py": "def helper(): pass\ndef run():\n" + "    pass\n" * 300 + "    helper()"}
        run = "repo/lib.py:2#run"
        self.assertEqual(graph(files), [
            (run, "possible_call", "repo/lib.py:1#helper"),
            (run + "/1~part", "part_of", run)])
