"""Reading JavaScript and TypeScript: what is found, what it calls, and what is left out on purpose."""
import json
import unittest

from agentnet import web
from agentnet.scan import parse
from agentnet.store import sync
from agentnet.adaptive import assist
from tests.test_collect import CONFLUENCE, JIRA, Workspace, when

SIM = """import { Panel } from './ui/panel.jsx';
import * as math from './math.js';
import Clock from './clock.js';
const LIMIT = 45;

export class Simulation extends Base {
  running = false;
  onDone = () => { this.finish('done'); };
  constructor(run, { tickHz = 30 } = {}) { super(); this.clock = new Clock(tickHz); }
  start() { this.tick(); }
  async tick() { if (this.delay >= LIMIT) { this.finish(`late ${this.label(`x${1}`)}`); } }
  #hidden() { return math.half(2); }
  get label() { return "}"; }
  finish(text) { return text.replace(/[}/]/g, ''); }
}
export const View = memo(({ start }) => {
  start();
  return <Panel title="Don't stop"><Row /></Panel>;
});
function Row() { return <div>it's {1}</div>; }
"""
SHAPES = """export default async function () { return 1 }
const pick = async <T,>(a: T): Promise<{ id: T }> => { return { id: a } }
const double = x => x * 2
export const api = { async createRun(id) { return id }, list: () => [], deep: { save: function () {} } };
app.use = function use(fn) { return fn };
Store.prototype.get = function (key) { return key };
exports.stop = () => {};
router.post('/refund/:id', async (req, res) => { res.send(1) });
export function over(a: string): string
export function over(a: number): number
export function over(a: any) { return a }
class Box<T = {}> implements Shape<T> { private async load?(): void; public open(): void { } }
type A = { run(): void };
(function () { function inside() {} })();
"""
TESTS = """describe('charging', () => {
  beforeEach(() => { reset() });
  it('stops at 80 percent', () => { expect(stopCharge(80)).toBe(true) });
  test.each([1])('keeps %i', (n) => {});
});
"""


class TestReader(unittest.TestCase):
    def names(self, text):
        return [name for _, _, name in web.definitions(text)]

    def test_classes_components_and_text_that_looks_like_code(self):
        self.assertEqual(self.names(SIM), ["onDone", "constructor", "start", "tick", "hidden", "label", "finish", "View", "Row"])
        found = {n: (a, b) for a, b, n in web.definitions(SIM)}
        self.assertEqual((found["finish"], found["View"], found["Row"]), ((14, 14), (16, 19), (20, 20)))

    def test_every_common_shape(self):
        self.assertEqual(sorted(self.names(SHAPES)), sorted(["default", "pick", "double", "createRun", "list", "save", "use", "get", "stop", "post_refund_id", "over", "open", "inside"]))

    def test_tests_get_their_title_as_a_name(self):
        kinds = {name: kind for kind, name, _, _ in parse("repo/web/charging.test.js", TESTS)}
        self.assertEqual(kinds["stops_at_80_percent"], "test")

    def test_broken_files_never_stop_a_sync(self):
        for text in ("export function run( {", "}}}}", "`${", "class {", "/", "const a = ", "(" * 3000, "<" * 500, "`" * 99, "import", "a=>", "\\", "function", "it('"):
            with self.subTest(text[:12]):
                web.definitions(text)
                web.outline(text)
                web.comparisons(text, 1)

    def test_numbers_that_can_be_checked(self):
        for body, expected in (("function f(d) { if (d >= 60) { go() } }", {"d": ([">=", 60], 7)}), ("late(d) { return this.delay > 45; }", {"delay": ([">", 45], 7)}),
                               ("const f = (d) => d <= LIMIT;", {"d": (["<=", 30], 2)}), ("function f(d, e) { if (d === 3 && e < 4) {} }", {"d": (["==", 3], 7), "e": (["<", 4], 7)}),
                               ("function f(d) { if (d > 3 || x) {} }", {}), ("function f(d) { if (!(d > 3)) {} }", {}), ("function f(d) { if (d > 3) {} if (d > 9) {} }", {}),
                               ("function f(d, LIMIT) { const LIMIT = 2; return d > LIMIT }", {}), ("function f(d) { return d > 2.5 }", {}), ("function f(d) { return d > 3 ? 1 : 2 }", {})):
            with self.subTest(body):
                self.assertEqual(web.comparisons(body, 7, {"LIMIT": [30, 2]}), expected)


class TestProject(Workspace):
    def write(self, name, text):
        place = self.base/name
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text, encoding="utf8")

    def setUp(self):
        super().setUp()
        self.write("code/src/simulation.js", SIM)
        self.write("code/src/ui/panel.jsx", "export function Panel({ title }) { return title }\nexport const Other = () => <Panel />;\n")
        self.write("code/src/math.js", "export function half(x) { return x / 2 }\n")
        self.write("code/src/clock.js", "export default class Clock {\n  constructor(hz) { this.hz = hz }\n  advance() {}\n}\n")
        self.write("code/src/shadow.js", "import { half } from './math.js';\nexport function quiet(half) { return half(1) }\nexport function go(clock) { clock.advance(); clock.get(); }\n")

    def links(self, rel="possible_call"):
        short = lambda k: k.rpartition("#")[2] or k
        return {(short(a), short(b), basis) for a, r, b, basis in self.rows("SELECT src,rel,dst,basis FROM link") if r == rel}

    def test_calls_follow_imports_methods_and_components(self):
        self.save()
        sync(self.path, self.remote)
        calls = self.links()
        for expected in (("start", "tick", "source"), ("tick", "finish", "source"), ("onDone", "finish", "source"), ("hidden", "half", "import"),
                         ("View", "Panel", "import"), ("View", "Row", "source"), ("Other", "Panel", "source"), ("go", "advance", "only method with this name")):
            self.assertIn(expected, calls)
        self.assertFalse({c for c in calls if c[0] == "quiet" or c[:2] in (("View", "start"), ("go", "get"))})

    def test_a_page_that_names_a_file_leads_to_its_code(self):
        self.save(CONFLUENCE)
        self.remote.pages = {"1": dict(title="Design", body="<h1>Design</h1><h2>Halving</h2><p>Rounding happens in <code>src/math.js</code>.</p><h2>Other</h2><p>See index.js and https://example.com/src/clock.js</p>")}
        sync(self.path, self.remote)
        named = {(a, b) for a, b, _ in self.links("names_file")}
        self.assertEqual({b for _, b in named}, {"half"})
        reply = assist(self.path, "Rounding while halving is wrong")
        self.assertIn("repo/src/math.js:1#half", reply["context"]["implementation"])

    def test_a_ticket_number_leads_to_the_code_that_the_ticket_names(self):
        self.save(JIRA)
        self.remote.tickets = {"OPS-1": dict(title="Starting takes too long", at=when(1), body="Start the run.\n\nThe number comes from _spread, see src/simulation.js."),
                               "OPS-2": dict(title="Other", at=when(1), body="Nothing")}
        self.write("code/src/spread.js", "export function _spread(x) { return x }\nexport function startRun() { return 1 }\n")
        self.sync()
        self.assertEqual(assist(self.path, "OPS-1")["context"]["implementation"][0], "repo/src/spread.js:1#_spread")

    def test_the_page_says_30_and_the_code_says_45(self):
        self.write("code/src/late.js", "const LIMIT = 45;\nexport function signalDelay(delay) {\n  return delay >= LIMIT;\n}\n")
        self.save(CONFLUENCE)
        self.remote.pages = {"1": dict(title="Delivery", body="<h1>Delivery</h1><h2>Signal delay</h2><p>signalDelay must report a delay of at least 30 minutes.</p>")}
        sync(self.path, self.remote)
        from agentnet.review import Session
        card = Session(self.path, "Maya").view()["proposals"][0]
        self.assertIn(([">=", 45], 30, "different"), [(c["observed"], c["expected"], c["status"]) for c in card["checks"]])


class TestOthers(unittest.TestCase):
    def test_go_and_rust(self):
        go = 'package a\n\nfunc (s *Store) Get(k string) error {\n\tif x { return "}" }\n\treturn nil\n}\n\nfunc Map[T any](v T) {\n}\n'
        rust = "pub fn open(a: u8) -> u8 {\n    a\n}\n\nimpl A {\n    pub(crate) async fn load<T>(&self)\n    where T: B {\n        1;\n    }\n}\ntrait C { }\nfn sign(&self);\n"
        self.assertEqual([(n, a, b.count("\n")+a) for k, n, a, b in parse("repo/a.go", go) if k == "symbol"], [("Get", 3, 6), ("Map", 8, 9)])
        self.assertEqual([(n, a, b.count("\n")+a) for k, n, a, b in parse("repo/a.rs", rust) if k == "symbol"], [("open", 1, 3), ("load", 6, 9), ("sign", 12, 12)])


if __name__ == "__main__":
    unittest.main()
