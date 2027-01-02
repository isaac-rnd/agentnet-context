"""The number reader: where a number stands, what it is called, and when two numbers are the same."""
import unittest

from agentnet import figures

PY = """from datetime import timedelta
REFUND_DAYS = 30
LIMITS = {"gold": 50, "basic": 10}
PAUSE = timedelta(minutes=15)
MONTH = 30 * 24 * 60 * 60


class Order:
    max_items = 20
    title = CharField(max_length=80)

    def late(self, minutes, grace=5):
        if minutes >= 60:
            return True
        return self.wait > grace


def can_refund(age_days):
    price = min(age_days, 90)
    return age_days <= REFUND_DAYS and int(os.environ.get("TRIES", 3))
"""
JS = """const LIMIT = 45;
export const config = { http: { timeout: 3000, retries: 4 } };
export function late(minutes, grace = 5) { return minutes > LIMIT && this.size !== 9; }
const tries = options.tries ?? 7;
setTimeout(stop, 250);
"""


def table(path, text):
    return {r["address"].partition("#")[2]: (r["op"], r["value"], r["unit"]) for r in figures.read(path, text) if r["sure"]}


class TestReader(unittest.TestCase):
    def test_python(self):
        found = table("a.py", PY)
        for key, expected in {"REFUND_DAYS": ("<=", 30, "day"), "LIMITS['gold']": ("==", 50, None), "PAUSE=timedelta(minutes)": ("==", 15, "minute"), "MONTH": ("==", 2592000, "month"),
                              "Order:max_items": ("==", 20, None), "Order:title=CharField(max_length)": ("==", 80, None), "Order.late:grace=": ("==", 5, None),
                              "Order.late:minutes": (">=", 60, "minute"), "can_refund:price=min(age_days)": ("<=", 90, None)}.items():
            with self.subTest(key):
                self.assertEqual(found.get(key, "missing")[:2], expected[:2])
                if expected[2]:
                    self.assertEqual(found[key][2], expected[2])
        self.assertIn(3, [v for _, v, _ in found.values()])

    def test_javascript_and_settings(self):
        found = table("a.js", JS)
        self.assertEqual(found["LIMIT"][:2], (">", 45))
        self.assertEqual({v for _, v, _ in found.values()}, {45, 3000, 4, 5, 9, 7, 250})
        self.assertEqual(table("a.yaml", "upload:\n  max_size_mb: 25\nname: x\n"), {"upload.max_size_mb": ("==", 25, "mb")})
        self.assertEqual(table("a.json", '{"a": {"days": 3}, "list": [1, 2]}'), {"a.days": ("==", 3, "day")})
        self.assertEqual(table("a.toml", "[http]\ntimeout = 30\n"), {"http.timeout": ("==", 30, None)})

    def test_numbers_inside_text_and_the_second_of_two(self):
        found = table("a.js", "const keep = '10 years';\nconst q = `SELECT 1\n  WHERE at < NOW() - interval '3 month'`;\n")
        self.assertEqual(found["keep 'year'"], ("==", 10, "year"))
        self.assertEqual(found["q 'interval month'"], ("==", 3, "month"))
        rows = figures.read("a.py", "@limiter.limit('5/hour')\ndef ask():\n    if size > 10:\n        stop()\n    if size > 20:\n        stop()\n")
        self.assertEqual([(r["value"], r["unit"]) for r in rows if r["role"] == "text"], [(5, None)])
        self.assertEqual([r["address"] for r in rows if r["key"] == "size"], ["a.py#ask:size~1of2", "a.py#ask:size~2of2"])

    def test_an_address_survives_edits_and_sees_only_its_own_number(self):
        before = table("a.py", PY)
        after = table("a.py", "# a comment\n\n"+PY.replace("REFUND_DAYS = 30", "REFUND_DAYS = 14"))
        self.assertEqual(before.keys(), after.keys())
        self.assertEqual({k for k in before if before[k] != after[k]}, {"REFUND_DAYS"})

    def test_a_number_without_its_own_name_is_not_sure(self):
        rows = figures.read("a.py", "def f(x):\n    if x > 3:\n        return 1\n    if x > 9:\n        return 2\n")
        self.assertFalse(any(r["sure"] for r in rows if r["key"] == "x"))

    def test_odd_files_never_raise(self):
        for name, text in (("a.py", "def ("), ("a.js", "}}}{"), ("a.js", "window[x] = function () { return 3 }"), ("a.json", "{"), ("a.toml", "a ="), ("a.yaml", "\t- : 3"), ("a.py", "x = 1/0\ny = 1e999"), ("a.ts", "<"*4000), ("a.py", "("*3000)):
            with self.subTest(text[:12]):
                figures.read(name, text)

    def test_units(self):
        for a, ua, b, ub, expected in ((30, "day", 720, "hour", True), (20, "percent", .2, None, True), (10, "mb", 10485760, "byte", True), (10, "mb", 10000000, "byte", True), (3, "minute", 180, "second", True),
                                       (14, "day", 30, "day", False), (6, "month", 365, "day", False), (1, "year", 365, "day", True), (1, "year", 180, "day", False), (1, "year", 31536000, "second", True), (.5, "year", 6, "month", True), (1, "month", 30, "day", True), (14, "day", 14, None, True), (50, "euro", 5000, "cent", True), (50, "euro", 50, "day", None), (2, "week", 14, "day", True)):
            with self.subTest((a, ua, b, ub)):
                self.assertIs(figures.same(a, ua, b, ub), expected)

    def test_where_the_line_is_drawn(self):
        for page, code, expected in ((("<=", 14), ("<", 15), False), (("<=", 14), (">", 14), False), (("<=", 14), ("<", 14), True), ((">=", 18), ("<", 18), False), ((">=", 18), (">", 18), True), (("", 14), ("<", 14), None)):
            with self.subTest((page, code)):
                self.assertIs(figures.border(page, code), expected)


if __name__ == "__main__":
    unittest.main()
