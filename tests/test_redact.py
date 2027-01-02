import ast
import json
from pathlib import Path
import random
import string
import tempfile
import time
import unittest
from unittest.mock import patch

from agentnet import redact
from agentnet.redact import clean
from agentnet.store import sync

pick = random.Random(7)
PLAIN = string.ascii_letters + string.digits


def made(n, letters=PLAIN):
    return "".join(pick.choice(letters) for _ in range(n))


LOW, LONG = "S3cure!pass99", made(40)
PYTHON = [('api_key = "@"', LONG), ("PASSWORD = '@'", LOW), ('password = "@"', "hunter2"), ('password = "@"', "correct horse battery staple"),
          ('cfg = {"password": "@"}', LOW), ('connect(host, password="@")', LOW), ('DB_PASS = "@"', LOW), ('passwd = "@"', LOW), ('password: str = "@"', LOW),
          ('token = os.getenv("TOKEN", "@")', LONG), ('os.environ.setdefault("API_KEY", "@")', LONG), ('SECRET_KEY = b"@"', LONG), ('token = f"@"', LONG),
          ('password = """@"""', LOW), ('password = """\n@\n"""\nx = 1', LOW), ('password = (\n    "@"\n)', LOW), ('DB = "postgres://app:@@db.internal/shop"'.replace("@@", "@\u0040"), "S3cure99pass"),
          ('headers = {"Authorization": "Bearer @"}', LONG), ('auth = "Basic @"', "YXBwOlMzY3VyZSFwYXNzOTk="), ('x = "@"', "AKIA"+made(16, "ABCDEFGHJK234567")),
          ('aws_secret_access_key = "@"', LONG), ('x = "@"', "github_pat_"+made(60)), ('x = "@"', "ghp_"+made(36)), ('x = "@"', "glpat-"+made(20)),
          ('x = "@"', "xoxb-123456789012-"+made(24)), ('x = "@"', "sk-ant-api03-"+made(60)), ('x = "@"', "AIza"+made(35)), ('x = "@"', "ATATT3xFfGF0"+made(60)),
          ('x = "@"', "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0."+made(43)), ("# old password: @", LOW), ('credentials = "@"', LONG), ('SIGNING_KEY = "@"', LONG),
          ('config["SECRET_KEY"] = "@"', LONG), ('def f(token="@"): pass', LONG), ('ok = password == "@"', LOW)]
OTHER = [("a.yaml", "password: @", LOW), ("a.properties", "spring.datasource.password=@", LOW), ("a.toml", 'token = "@"', LONG), ("a.ts", 'const token = "@";', LONG),
         ("a.java", 'String PASSWORD = "@";', LOW), ("a.js", 'x = "@"', "ghp_"+made(36)), ("a.md", "see postgres://app:@\u0040db/shop", "S3cure99pass"),
         ("a.py", 'K = """-----BEGIN RSA PRIVATE KEY-----\n@\n"""', LONG), ("a.py", 'def broken(:\n  token = "@"', LONG)]


class TestRedact(unittest.TestCase):
    def test_known_shapes_are_hidden(self):
        for form, secret in PYTHON:
            text = form.replace("\u0040", secret, 1)
            with self.subTest(form):
                out = clean("app.py", text)
                self.assertNotIn(secret, out)
                self.assertEqual(out.count("\n"), text.count("\n"))
                ast.parse(out)

    def test_other_files_are_left_out_whole(self):
        for name, form, secret in OTHER:
            with self.subTest(form):
                self.assertIsNone(clean(name, form.replace("\u0040", secret, 1)))

    def test_ordinary_code_is_kept(self):
        for text in ("token = self.stream.current\n", "def verify(password):\n    return hash(password)\n", "if token.kind == EOF:\n    raise Done\n",
                     "tokens = list(lex(text))\n", 'label = "Reset your password"\n', "LIMIT = 20\n", "secret = load_secret(name)\n"):
            with self.subTest(text):
                self.assertEqual(clean("app.py", text), text)

    def test_hostile_files_are_cheap(self):
        started = time.monotonic()
        for text in ("token"*50000, 'token="'+"a"*250000, "# "+"password "*27000, "#token:"+" "*250000, '"://'+"a:"*120000+'"', 'x="'+"token=a "*30000+'"'):
            clean("app.py", text)
        self.assertLess(time.monotonic()-started, 20)

    def test_files_stay_searchable_and_skipped_ones_are_reported(self):
        with tempfile.TemporaryDirectory() as hold:
            base = Path(hold)
            (base/"code").mkdir()
            (base/"code/lexer.py").write_text('def next_kind(self):\n    token = self.stream.current\n    return token.kind\n\n\nPASSWORD = "'+LOW+'"\n')
            (base/"code/app.yaml").write_text("password: "+LOW+"\n")
            path = base/"agentnet.json"
            path.write_text(json.dumps(dict(root="code", allow_folder=True, provider="hash")))
            for turn in range(3):
                with patch.object(redact, "clean", wraps=redact.clean) as work:
                    found = sync(path)
                self.assertEqual((found["skipped"]["files"], found["nodes"]), (["app.yaml"], 2))
                self.assertEqual(work.call_count, 0 if turn else 2)
            self.assertFalse(any(LOW.encode() in f.read_bytes() for f in (base/".agentnet").rglob("*") if f.is_file()))
            (base/"code/app.yaml").write_text("password: ${DB}\n")
            self.assertNotIn("skipped", sync(path))


if __name__ == "__main__":
    unittest.main()
