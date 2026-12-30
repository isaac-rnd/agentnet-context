from contextlib import closing
import importlib.util
import json
from unittest import skipUnless
from unittest.mock import patch

from agentnet.store import connect, sync
from agentnet import syntax
from tests.test_engine import Fixture


@skipUnless(importlib.util.find_spec("tree_sitter"), "install the syntax extra")
class SyntaxTest(Fixture):
    def setUp(self):
        super().setUp()
        self.cfg = json.loads((self.root/"fulfillment.json").read_text())
        self.cfg["parser"] = "tree-sitter"
        self.code = self.root / "fulfillment"
        self.refresh()

    def edges(self):
        with closing(connect(self.path)) as db:
            return [tuple(row) for row in db.execute("SELECT src,dst FROM edge WHERE rel='possible_call'")]

    def test_incremental(self):
        self.assertEqual(len(self.edges()), 2)
        with patch.object(syntax, "extract", wraps=syntax.extract) as parser:
            sync(self.path)
            self.assertEqual(parser.call_count, 0)
            p = self.code / "web/retry.ts"
            p.write_text("export const other = x => x+1;")
            sync(self.path)
            self.assertEqual(parser.call_count, 1)
            self.assertEqual(len(self.edges()), 1)
            p.unlink()
            sync(self.path)
            with closing(connect(self.path)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM syntax_unit").fetchone()[0], 3)

    def test_go_and_js(self):
        files = {"a.go":"package shop\nfunc Rate() int { return 42 }",
                 "b.go":"package shop\nfunc Price() int { return Rate() }",
                 "a.js":"export default function rate() {return 42}",
                 "b.js":"import amount from './a.js'; export function price(){ return amount() }",
                 "c.tsx":"export class View { show() {return <p>{this.message()}</p>} message(){return 'hi'} }"}
        for file, source in files.items():
            (self.code / file).write_text(source)
        self.refresh()
        links = self.edges()
        for src,dst in [("#Price","#Rate"),("#price","#rate"),("#show","#message")]:
            self.assertTrue(any(a.endswith(src) and b.endswith(dst) for a,b in links), links)

    def test_bad_file_and_shadow(self):
        (self.code / "a.ts").write_text("export function run( {")
        (self.code / "web/retry.test.ts").write_text(
            "import {exponentialBackoff as wait} from './retry'; export function check(wait:any){wait(2)}")
        self.refresh()
        self.assertEqual(len(self.edges()), 1)
        self.cfg["parser"] = "builtin"
        self.assertGreater(self.refresh()["changed"], 0)
        with closing(connect(self.path)) as db:
            self.assertFalse(db.execute("SELECT * FROM syntax_unit").fetchall())
