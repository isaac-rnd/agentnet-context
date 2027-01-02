"""Links come from the source. Anything ambiguous gives no link."""
import time
import unittest

from agentnet.links import mentioned, outline, resolve
from agentnet.scan import parse


def joined(**files):
    """Link a small project. File names use __ for folders."""
    files = {"repo/" + k.replace("____init__", "/=").replace("__", "/").replace("=", "__init__") + ".py": v for k, v in files.items()}
    keys = {(o, line, name): f"{o[5:-3]}.{name}@{line}" for o, text in files.items() for kind, name, line, _ in parse(o[5:], text) if kind in ("symbol", "test")}
    found = resolve({o: x for o, text in files.items() if (x := outline(o, text))}, keys, {o: o for o in files}, {})
    return {(a, rel, b): conf for a, rel, b, _, conf in found}


def calls(found, least=.7):
    return sorted((a.split("@")[0], b.split("@")[0]) for (a, rel, b), conf in found.items() if rel == "possible_call" and conf >= least)


class TestResolve(unittest.TestCase):
    def test_tests_in_classes_and_with_decorators(self):
        battery = "def low_battery(car, percent):\n    return percent <= 10\n"
        for test in ("def test_low():\n    assert low_battery(None, 5)\n",
                     "class T(unittest.TestCase):\n    def test_low(self):\n        assert low_battery(None, 5)\n",
                     "@pytest.mark.slow\ndef test_low():\n    assert low_battery(None, 5)\n"):
            with self.subTest(test):
                self.assertEqual(calls(joined(app__battery=battery, tests__test_a="import pytest, unittest\nfrom app.battery import low_battery\n\n"+test)),
                                 [("tests/test_a.test_low", "app/battery.low_battery")])

    def test_methods_bases_attributes_and_packages(self):
        found = joined(shop__queue="class Base:\n    def push(self): pass\n    def close_all(self): pass\nclass Queue(Base):\n    def __init__(self): pass\n    def push(self):\n        super().push()\n        self.close_all()\n",
                       shop____init__="from .queue import Queue\n", app="import shop\nfrom shop import Queue as Q\nclass App:\n    def __init__(self):\n        self.queue = Q()\n"
                       "    def run(self):\n        self.queue.close_all()\ndef one(q: Q):\n    q.push()\ndef two():\n    q = shop.Queue()\n    q.push()\n")
        self.assertEqual(calls(found), [
            ("app.__init__", "shop/queue.__init__"), ("app.one", "shop/queue.push"), ("app.run", "shop/queue.close_all"), ("app.two", "shop/queue.__init__"),
            ("app.two", "shop/queue.push"), ("shop/queue.push", "shop/queue.close_all"), ("shop/queue.push", "shop/queue.push")])
        self.assertIn(("shop/queue.push@6", "overrides", "shop/queue.push@2"), found)

    def test_names_that_change_give_no_link(self):
        b = "def load():\n    pass\n"
        for title, files in {
                "loop variable": dict(a="def run():\n  pass\ndef go(jobs):\n  for run in jobs:\n    run()\n"),
                "tuple": dict(a="def enc():\n  pass\ndef go(p):\n  enc, dec = p\n  enc()\n"),
                "keyword arguments": dict(a="def hooks():\n  pass\ndef go(**hooks):\n  return show(hooks)\n"),
                "comprehension": dict(a="def item():\n  pass\ndef go(xs):\n  return [item() for item in xs]\n"),
                "exception": dict(a="def error():\n  pass\ndef go():\n  try: pass\n  except Exception as error:\n    error()\n"),
                "import inside another function": dict(a="def one():\n  from b import load\ndef two():\n  load()\n", b=b),
                "module rebinding": dict(a="from b import load\nload = object()\ndef one():\n  load()\n", b=b),
                "fallback import": dict(a="try:\n  import fast\nexcept ImportError:\n  def fast():\n    pass\ndef go():\n  fast()\n"),
                "two meanings": dict(a="class A:\n  def go(self): pass\nclass B:\n  def go(self): pass\ndef f():\n  x = A()\n  x = B()\n  x.go()\n"),
                "two files with one import name": dict(app=b, src__app=b, t="from app import load\ndef go():\n  load()\n"),
                "lambda": dict(a="def key():\n  pass\ndef go(xs):\n  return sorted(xs, key=lambda key: key())\n"),
                "star import": dict(a="from b import *\ndef go():\n  load()\n", b=b),
                "common method name": dict(a="class Ledger:\n  def commit(self): pass\n", b="def go(db):\n  db.commit()\n"),
                "library function": dict(a="class Box:\n  def urlencode(self): pass\n", b="import urllib.parse\ndef go():\n  urllib.parse.urlencode({})\n")}.items():
            with self.subTest(title):
                self.assertEqual(calls(joined(**files), 0), [])

    def test_a_guess_is_marked_as_one(self):
        found = joined(a="class Plan:\n  def next_charger(self): pass\n", b="def go(plan):\n  plan.next_charger()\n")
        self.assertEqual((calls(found), calls(found, .5)), ([], [("b.go", "a.next_charger")]))

    def test_scopes_and_cycles(self):
        self.assertEqual(calls(joined(a="def go():\n  from b import load\n  load()\n", b="def load():\n  pass\n")), [("a.go", "b.load")])
        self.assertEqual(calls(joined(a="def outer():\n  def inner():\n    pass\n  inner()\n")), [("a.outer", "a.inner")])
        self.assertEqual(calls(joined(a="class A(B):\n  pass\nclass B(A):\n  def go(self):\n    self.nope()\n")), [])
        self.assertEqual(calls(joined(p____init__="from .m import x\n", p__m="from . import x\ndef go():\n  x()\n")), [])
        self.assertEqual(calls(joined(a="class R:\n  def go(self): pass\n", b="import a\nclass R(a.R): pass\n", c="import b\nclass R(b.R): pass\ndef f():\n  R().go()\n")), [("c.f", "a.go")])

    def test_hostile_files_are_cheap(self):
        started = time.monotonic()
        for text in ("Q()"+".where()"*900, "x = "+"("*200+"1"+")"*200, "def go(x: 'a\\x00b'): pass\n", "def go(x: '"+"("*300+"'): pass\n",
                     "\n".join(f"def f{i}():\n  f{i+1}()" for i in range(3000))):
            joined(a="class Q:\n  def where(self): pass\n"+text+"\n")
        self.assertLess(time.monotonic()-started, 15)

    def test_documents_name_code_only_in_code_style(self):
        self.assertEqual(mentioned("Turn on the default view and call low_battery, `show`, nextStop, app.battery.low or run()."),
                         {"low_battery", "show", "nextStop", "app.battery.low", "run"})


if __name__ == "__main__":
    unittest.main()
