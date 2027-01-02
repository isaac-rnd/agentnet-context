"""Every number that code or settings give a name, with an address that holds no line number.

read(path, text) returns rows with address, scope, key, role, op, value, unit, line, near and sure.
An address looks like shop/rules.py#can_refund:age_days, conf/app.yaml#upload.max_size_mb or shop/models.py#Order:name=CharField(max_length).
The operator and the value are not part of it, because those are what a check watches. No project code runs.
"""
import ast
from collections import Counter
import json
import re
import tomllib
import warnings

from . import web
from .features import terms

SETTINGS = (".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".properties")
OPS = {ast.GtE: ">=", ast.LtE: "<=", ast.Lt: "<", ast.Gt: ">", ast.Eq: "==", ast.NotEq: "!="}
FLIP = {">=": "<=", "<=": ">=", "<": ">", ">": "<", "==": "==", "!=": "!="}
UNIT = {w: u for u, ws in dict(ms="ms millis millisecond milliseconds", second="s sec secs second seconds", minute="min mins minute minutes", hour="h hr hrs hour hours",
        day="day days", week="week weeks", month="month months", year="year years age", percent="percent percentage pct", kb="kb", mb="mb megabyte megabytes", gb="gb", byte="byte bytes",
        character="char chars character characters len length", time="attempt attempts try tries retry retries failure failures times").items() for w in ws.split()}
# (family, size) so that 30 days and 720 hours can be compared. Months and years have no fixed length and are never converted.
SIZE = dict(ms=("t", .001), second=("t", 1), minute=("t", 60), hour=("t", 3600), day=("t", 86400), week=("t", 604800), byte=("b", 1), kb=("b", 1024), mb=("b", 1024**2), gb=("b", 1024**3))
MONEY = ("euro", "dollar", "pound")
CLOCK = {"timedelta", "relativedelta", "add_days", "add_months", "add_to_date", "setTimeout", "sleep"}
GETTERS = {"get", "getenv", "getattr", "env", "int", "setdefault", "get_int", "getint"}


def unit_of(name):
    """The unit a name itself states. min and h are only units as the last word; `len(x)` and `.length` count characters or items."""
    ws = terms(name)
    found = [UNIT[w] for n, w in enumerate(ws) if w in UNIT and (len(w) > 3 or w in ("day", "age", "sec", "pct", "len", "try") or n == len(ws)-1)]
    found = [u for u in found if not (u == "character" and len(set(found)) > 1)]
    return found[-1] if found else None


def fold(n):
    """Value of a number or of plain arithmetic on numbers, such as 30 * 24 * 60 * 60. None for anything else."""
    if isinstance(n, ast.Constant): return n.value if type(n.value) in (int, float) else None
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
        v = fold(n.operand); return None if v is None else -v
    if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mult, ast.Add, ast.Sub, ast.Div)):
        a, b = fold(n.left), fold(n.right)
        if a is None or b is None or isinstance(n.op, ast.Div) and not b: return None
        return {ast.Mult: a*b, ast.Add: a+b, ast.Sub: a-b}[type(n.op)] if not isinstance(n.op, ast.Div) else a/b
    if isinstance(n, ast.Call) and len(n.args) == 1 and not n.keywords and isinstance(n.func, ast.Name) and n.func.id in ("Decimal", "float", "int"):
        a = n.args[0]
        if isinstance(a, ast.Constant) and isinstance(a.value, str) and re.fullmatch(r"-?\d+(\.\d+)?", a.value): return float(a.value) if "." in a.value else int(a.value)
        return fold(a)


def short(n):
    try: return re.sub(r"\s+", " ", ast.unparse(n))[:120]
    except (ValueError, RecursionError): return "?"


def callee(n):
    return getattr(n.func, "attr", getattr(n.func, "id", "")) or "call"


def finish(path, rows):
    """Number equal names in the order of the file, as `name~2of3`. When the count changes, such an address is gone, so it never slides to a neighbour."""
    rows.sort(key=lambda r: r["line"])
    stem, seen, nth = re.sub(r"\.\w+$", "", path), Counter((r["scope"], r["key"]) for r in rows), Counter()
    for r in rows:
        k = (r["scope"], r["key"])
        nth[k] += 1
        r["sure"] = seen[k] == 1 and not r.pop("weak", False)
        r["address"] = f"{path}#{r['scope']}{':' if r['scope'] and r['key'] else ''}{r['key']}" + (f"~{nth[k]}of{seen[k]}" if seen[k] > 1 else "")
        r["path"], r["near"] = path, " ".join([stem.replace("/", " "), r["scope"], r.get("near", "")])
        r["unit"] = r.get("unit") or (unit_of(r["name"]) if r["role"] != "text" else None)
    return rows


QUANTITY = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(/|per\s+|an?\s+)?\s*([A-Za-z]+)\s*")
INTERVAL = re.compile(r"(?i)\binterval\s+'(\d+(?:\.\d+)?)\s+([a-z]+)'")


def quantities(text):
    """(value, unit, label, lines before it) for text that is a quantity, such as '10 years' and '5/hour', and for intervals in SQL."""
    number = lambda s: float(s) if "." in s else int(s)
    whole = QUANTITY.fullmatch(text[:60]) if len(text) <= 60 else None
    if whole and whole[3].lower() in UNIT:
        # In 5/hour the unit belongs to the period, not to the 5.
        yield number(whole[1]), None if whole[2] else UNIT[whole[3].lower()], ("per " if whole[2] else "")+UNIT[whole[3].lower()], 0
    for m in INTERVAL.finditer(text):
        if m[2].lower() in UNIT:
            yield number(m[1]), UNIT[m[2].lower()], "interval "+UNIT[m[2].lower()], text[:m.start()].count("\n")


def python(path, text):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore'); tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError): return None
    rows, uses, tops = [], {}, set()

    def add(n, v, scope, key, role, op=None, **more):
        rows.append(dict(scope=".".join(scope), key=key, role=role, op=op, value=v, line=n.lineno, col=n.col_offset, end=n.end_col_offset, name=more.pop("name", key), **more))

    def visit(n, scope, to, near=""):
        """`to` is what the value ends up in: a variable, an attribute, a dict key path."""
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in n.decorator_list: visit(d, scope+[n.name], "@")
            inner = scope+[n.name]
            if not isinstance(n, ast.ClassDef):
                a = n.args; pos = [*a.posonlyargs, *a.args]; near = " ".join(x.arg for x in [*pos, *a.kwonlyargs])
                for arg, d in [*zip(pos[len(pos)-len(a.defaults):], a.defaults), *zip(a.kwonlyargs, a.kw_defaults)]:
                    if d is not None:
                        v = fold(d)
                        if v is not None: add(d, v, inner, f"{arg.arg}=", "default", "==", name=arg.arg)
                        else: visit(d, inner, arg.arg+"=", near)
            for s in n.body: visit(s, inner, "", near)
            return
        if isinstance(n, ast.Assign) or isinstance(n, (ast.AnnAssign, ast.AugAssign)) and n.value is not None:
            t = n.targets[0] if isinstance(n, ast.Assign) else n.target
            if isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple) and len(t.elts) == len(n.value.elts):
                for x, y in zip(t.elts, n.value.elts): value(y, scope, short(x), near)
                return
            if not scope and isinstance(t, ast.Name): tops.add(t.id)
            return value(n.value, scope, short(t), near)
        if isinstance(n, ast.Return) and n.value is not None: return value(n.value, scope, "return", near)
        if isinstance(n, ast.Compare):
            left = n.left
            for op, right in zip(n.ops, n.comparators):
                a, b, sign = fold(left), fold(right), OPS.get(type(op))
                if b is not None and a is None and sign: add(right, b, scope, short(left), "comparison", sign, near=near)
                elif a is not None and b is None and sign: add(left, a, scope, short(right), "comparison", FLIP[sign], near=near)
                elif isinstance(right, ast.Name) and sign: uses.setdefault(right.id, []).append((".".join(scope), short(left), sign, near))
                elif isinstance(left, ast.Name) and sign and a is None: uses.setdefault(left.id, []).append((".".join(scope), short(right), FLIP[sign], near))
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, (ast.List, ast.Tuple, ast.Set)):
                    for i, e in enumerate(right.elts):
                        if fold(e) is not None: add(e, fold(e), scope, f"{short(left)} in", "choice", "==", near=near)
                elif b is None: visit(right, scope, to, near)
                left = right
            if fold(n.left) is None: visit(n.left, scope, to, near)
            return
        if isinstance(n, (ast.Call, ast.Dict, ast.IfExp, ast.BoolOp, ast.BinOp, ast.List, ast.Tuple, ast.Set)): return value(n, scope, to, near)
        if isinstance(n, ast.Subscript):
            visit(n.value, scope, to, near)
            for x in ast.walk(n.slice):
                if fold(x) is not None and isinstance(x, ast.Constant): add(x, x.value, scope, short(n), "position", near=near, weak=True)
            return
        if isinstance(n, ast.Constant):
            if fold(n) is not None: add(n, n.value, scope, to or "value", "other", near=near, weak=True)
            return
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load): uses.setdefault(n.id, []).append((".".join(scope), to, None, near))
        for c in ast.iter_child_nodes(n): visit(c, scope, to, near)

    def value(n, scope, to, near):
        v = fold(n)
        if v is not None:
            role = "return" if to == "return" else "item" if to.endswith("]") else "constant" if not scope or to.isupper() else "assigned"
            return add(n, v, scope, to or "value", role, "==", near=near)
        if isinstance(n, ast.Dict):
            for k, x in zip(n.keys, n.values):
                value(x, scope, f"{to}[{short(k)}]" if k is not None else to, near)
                if k is not None and fold(k) is not None and abs(fold(k)) > 1: add(k, fold(k), scope, f"{to} key", "choice", near=near, weak=True)
        elif isinstance(n, ast.IfExp):
            visit(n.test, scope, to, near)
            value(n.body, scope, f"{to} if {short(n.test)}", near); value(n.orelse, scope, f"{to} else {short(n.test)}", near)
        elif isinstance(n, ast.BoolOp):
            for i, x in enumerate(n.values):
                if fold(x) is not None: add(x, fold(x), scope, f"{to} or".strip(), "default", "==", near=near+" "+short(n.values[0]), name=f"{to} {short(n.values[0])}")
                else: visit(x, scope, to, near)
        elif isinstance(n, ast.BinOp):
            for x, y in ((n.left, n.right), (n.right, n.left)):
                if fold(x) is not None: add(x, fold(x), scope, f"{to} {short(y)}".strip(), "math", near=near)
                else: visit(x, scope, to, near)
        elif isinstance(n, ast.Call):
            f, into = callee(n), (to+"=" if to and to not in ("@", "return") and not to.endswith("=") else "@" if to == "@" else "")
            if isinstance(n.func, ast.Attribute): visit(n.func.value, scope, to, near)
            if f in ("min", "max") and isinstance(n.func, ast.Name):
                others = [a for a in n.args if fold(a) is None]
                for a in n.args:
                    if fold(a) is not None: add(a, fold(a), scope, f"{into}{f}({', '.join(map(short, others))[:60]})", "limit", "<=" if f == "min" else ">=", near=near)
                    else: visit(a, scope, to, near)
                return
            named = next((a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and re.fullmatch(r"[\w.-]{2,60}", a.value)), "") if f in GETTERS else ""
            for i, a in enumerate(n.args):
                v = fold(a)
                if v is None:
                    if isinstance(a, (ast.List, ast.Tuple, ast.Set, ast.Dict)): value(a, scope, f"{into}{f}({i})", near)
                    else: visit(a, scope, to, near)
                elif named: add(a, v, scope, f"{into}{f}({named})", "default", "==", near=near, name=named)
                else: add(a, v, scope, f"{into}{f}({i})", "argument", "==", near=near, **({"unit": "day"} if f == "timedelta" and i == 0 else {"unit": "second"} if f == "sleep" else {}))
            for k in n.keywords:
                v, arg = fold(k.value), k.arg or "**"
                if v is None: visit(k.value, scope, f"{into}{f}({arg})", near) if not isinstance(k.value, (ast.Dict, ast.List, ast.Tuple)) else value(k.value, scope, f"{into}{f}({arg})", near)
                else: add(k.value, v, scope, f"{into}{f}({arg})", "named argument", "==", near=near+" "+to, name=f"{to} {arg}" if f not in CLOCK else f"{to} {arg}", **({"unit": UNIT.get(arg)} if f in CLOCK else {}))
        elif isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            for i, x in enumerate(n.elts):
                if fold(x) is not None: add(x, fold(x), scope, f"{to}[{i}]", "item", "==", near=near, weak=True)
                else: value(x, scope, f"{to}[{i}]", near)
        else: visit(n, scope, to, near)

    for s in tree.body: visit(s, [], "")

    def written(n, scope, to):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, n.name]
        elif isinstance(n, ast.Assign): to = short(n.targets[0])
        elif isinstance(n, ast.AnnAssign): to = short(n.target)
        elif isinstance(n, ast.Call): to = (to+"=" if to else "")+callee(n)
        elif isinstance(n, ast.keyword): to = f"{to}({n.arg})"
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            for v, unit, label, down in quantities(n.value):
                rows.append(dict(scope=".".join(scope), key=f"{to} '{label}'".strip(), role="text", op="==", value=v, unit=unit, line=n.lineno+down, name=to or label))
        for c in ast.iter_child_nodes(n): written(c, scope, to)
    written(tree, [], "")
    # A name given once at the top takes the words and the comparison of the places that use it.
    for r in rows:
        if r["role"] == "constant" and not r["scope"] and r["key"] in uses:
            at = uses[r["key"]]
            r["used"] = at[:6]; r["near"] = " ".join([r.get("near", ""), *(f"{a} {b} {d}" for a, b, _, d in at[:6])])
            ops = {c for _, _, c, _ in at if c}
            if len(ops) == 1: r["op"] = ops.pop()
    return finish(path, rows)


NUM = re.compile(r"\d[\d_]*(?:\.\d+)?$")
CMP = {"<", ">", "<=", ">=", "==", "===", "!=", "!=="}


def script(path, text):
    f = web.File(text); w, rows = f.words, []
    back = {b: a for a, b in f.match.items()}
    opens, stack = {}, []
    for i in range(len(w)):   # the bracket that holds each token
        if stack and f.match.get(stack[-1]) == i: stack.pop()
        opens[i] = stack[-1] if stack else -1
        if i in f.match: stack.append(i)
    spans = sorted(((x["head"], x["body"][1], (x["owner"]+"." if x["owner"] else "")+x["name"]) for x in f.found), key=lambda s: s[1]-s[0])
    line_scope = [""]*len(w)
    for a, b, name in reversed(spans):
        for k in range(a, min(b+1, len(w))): line_scope[k] = name

    def left(i):
        """Plain text of the expression that ends at i."""
        out = []
        while i >= 0 and len(out) < 14:
            if i in back: out.extend(reversed(w[back[i]:i+1])); i = back[i]-1; continue
            if w[i] in ("(", "{", "[", ",", ";", "=", "?", ":", "&", "|", "!", "return", "=>", "if") or w[i] in CMP: break
            if out and i+1 < len(w) and f.line[i] < f.line[i+1] and w[i+1] != "." and w[i] != ".": break   # code without semicolons
            if w[i] in ("const", "let", "var", "export"): break
            out.append(w[i]); i -= 1
        return "".join(reversed(out))[:100], i

    def right(i):
        out = []
        while i < len(w) and len(out) < 14:
            if w[i] in (")", "}", "]", ",", ";", "=", "?", ":", "&", "|", "{") or w[i] in CMP or w[i] in web.CONTROL: break
            if i in f.match: out.extend(w[i:f.match[i]+1]); i = f.match[i]+1; continue
            out.append(w[i]); i += 1
            if i < len(w) and f.line[i] > f.line[i-1] and w[i] != ".": break
        return "".join(out)[:100]

    def holder(i, depth=0):
        """Name path of the object, call or variable around token i."""
        o = opens.get(i, -1)
        if o < 0 or depth > 8: return ""
        p = w[o-1] if o else ""
        if w[o] == "{" and p == ":": return ".".join(x for x in (holder(o, depth+1), w[o-2].strip("'\"")) if x)
        if w[o] == "{" and p == "=": return left_name(o-2)
        if w[o] == "{" and p in ("(", ","):
            q = opens.get(o, -1); up = target(q)
            return (up+"=" if up else "")+left(q-1)[0]+"()" if q > 0 else ""
        if w[o] == "(" and NAME(p): return left(o-1)[0]+"()"
        if w[o] == "[": return holder(o, depth+1) or (left_name(o-2) if p == "=" else "")
        return ""

    def left_name(i):
        """Variable on the left of an `=`, past a type such as `: number`."""
        k, steps = i, 0
        while k >= 0 and steps < 12 and w[k] not in ("const", "let", "var", ";", "{", "}", "(", ","):
            if w[k] == ":" : return left(k-1)[0]
            k, steps = back.get(k, k)-1, steps+1
        return left(i)[0]
    NAME = lambda s: bool(web.NAME.fullmatch(s)) and s not in web.CONTROL

    def target(i):
        """`x` in `x = call(...)` and in `x: call(...)`, looking left from a bracket."""
        if i <= 0: return ""
        _, k = left(i-1)
        return left_name(k-1) if k > 0 and w[k] == "=" else w[k-1].strip("'\"") if k > 0 and w[k] == ":" and w[k-1].strip("'\"").isidentifier() else ""

    tops, i = {}, 0
    while i < len(w):
        if not NUM.match(w[i]):
            if w[i][0] in "'\"`" and len(w[i]) < 20_000:
                o, p = opens.get(i, -1), w[i-1] if i else ""
                to = left_name(i-2) if p == "=" else w[i-2].strip("'\"") if p == ":" and i > 1 else left(o-1)[0] if o > 0 and w[o] == "(" else ""
                for v, unit, label, down in quantities(w[i][1:-1]):
                    rows.append(dict(scope=line_scope[i], key=f"{to} '{label}'".strip(), role="text", op="==", value=v, unit=unit, line=f.line[i]+down, name=to or label))
            i += 1
            continue
        a = b = i
        number = lambda s: float(s.replace("_", "")) if "." in s else int(s.replace("_", ""))
        v = number(w[i])
        while b+2 < len(w) and w[b+1] in "*/" and NUM.match(w[b+2]) and w[a-1] not in "*/+-": v = v*number(w[b+2]) if w[b+1] == "*" else v/(number(w[b+2]) or 1); b += 2
        i = b+1
        p, after = w[a-1] if a else "", w[b+1] if b+1 < len(w) else ""
        if p == "-" and a > 1 and (w[a-2] in ("(", ",", "=", ":", "return", "[", "?") or w[a-2] in CMP): v, a = -v, a-1; p = w[a-1]
        scope, r = line_scope[a], None
        pp = w[a-2] if a > 1 else ""
        if p in CMP or p == "=" and pp in ("<", ">"):
            e, _ = left(a-2); r = dict(key=e, role="comparison", op=p[:2])
        elif after in CMP: r = dict(key=right(b+2), role="comparison", op=FLIP[after[:2]])
        elif p in "*/+-%" or after in ("*", "/", "+", "-", "%"):
            e = left(a-2)[0] if p in "*/+-%" else right(b+2); r = dict(key=(target(a) + " "+e).strip(), role="math", op=None)
        elif p == "=":
            o = opens[a]; params = o >= 0 and w[o] in "({" and (f.match.get(o, 0)+1 < len(w)) and w[o] == "(" and w[f.match.get(o, 0)+1] in ("{", "=>", ":")
            n = left_name(a-2) if not params else left(a-2)[0].split(":")[0] or w[a-2]
            if params and w[a-2] == "number": n = w[a-4]
            r = dict(key=n+("=" if params else ""), role="default" if params else "constant" if not scope else "assigned", op="==", name=n)
            if not scope and not params: tops[n] = r
        elif p == "|" and pp == "|" or p == "?" and pp == "?":
            e, k = left(a-3); t = left_name(k-1) if k > 0 and w[k] == "=" else w[k-1] if k > 0 and w[k] == ":" else ""
            r = dict(key=f"{t} or".strip() if t else e+" or", role="default", op="==", name=f"{t} {e}")
        elif p == ":" and (NAME(pp) or pp[:1] in "'\"") and w[opens[a]] == "{" and w[a-3] != "?":
            h = holder(a); n = pp.strip("'\""); r = dict(key=f"{h}.{n}" if h else n, role="named argument" if "()" in h else "item", op="==", name=f"{h} {n}", weak=not h and not scope)
        elif p in ("?", ":"):
            k, steps = a-1, 0
            while k > 0 and steps < 25 and w[k] not in ("=", "return", ";", "=>"): k, steps = back.get(k, k)-1, steps+1
            t = left_name(k-1) if w[k] == "=" else "return" if w[k] in ("return", "=>") else ""
            r = dict(key=f"{t} {'if' if p == '?' else 'else'}", role="assigned", op="==", weak=not t)
        elif p == "return" or p == "=>": r = dict(key="return", role="return", op="==")
        elif p == "{" and pp == "=" and after == "}": r = dict(key=f"<{w[a-3]}>", role="attribute", op="==", name=w[a-3], weak=True)
        elif w[opens[a]] in ("(", "[") if opens[a] >= 0 else False:
            o = opens[a]; n = 0; k = o+1
            while k < a: n += w[k] == ","; k = f.match.get(k, k)+1
            if w[o] == "[" and (NAME(w[o-1]) or w[o-1] in (")", "]")): r = dict(key=left(o-1)[0]+"[]", role="position", op=None, weak=True)
            elif w[o] == "[": r = dict(key=f"{holder(a)}[{n}]", role="item", op="==", weak=True)
            else:
                c, t = left(o-1)[0], target(o)
                if c in ("Math.min", "Math.max"):
                    other = right(f.match.get(a+1, a+1)+1) if after == "," else left(a-2)[0]
                    r = dict(key=(t+"=" if t else "")+f"{c}({other})", role="limit", op="<=" if c.endswith("min") else ">=")
                elif c: r = dict(key=(t+"=" if t else "")+f"{c}({n})", role="argument", op="==", **({"unit": "ms"} if c.endswith(("setTimeout", "setInterval")) else {}))
        if r is None: r = dict(key="value", role="other", op=None, weak=True)
        if not r["key"]: r["key"], r["weak"] = "value", True
        r.setdefault("name", r["key"]); rows.append(dict(r, scope=scope, value=v, line=f.line[a], raw=w[b] if a == b else None))
    named = {r["key"]: r for r in reversed(rows) if not r["scope"]}
    for k, x in enumerate(w):   # words of the functions that use a constant
        if x in tops and line_scope[k]:
            r = [named[x]] if x in named else []
            if r and len(r[0].setdefault("used", [])) < 6:
                sign = w[k-1][:2] if w[k-1] in CMP else FLIP[w[k+1][:2]] if k+1 < len(w) and w[k+1] in CMP else None
                e = left(k-2)[0] if w[k-1] in CMP else ""
                r[0]["used"].append((line_scope[k], e, sign, "")); r[0]["near"] = r[0].get("near", "")+f" {line_scope[k]} {e}"
                if sign: r[0]["op"] = sign
    return finish(path, rows)


def settings(path, text):
    """Numbers in settings files, by key path. YAML: plain `key: 30` lines and nesting by indentation only. Anchors, flow style and lists of maps are left out."""
    rows, suffix = [], path[path.rfind("."):]
    lines = text.split("\n")
    def put(keys, v, line=0, **more): rows.append(dict(scope="", key=".".join(keys), name=" ".join(keys[-2:]), near=" ".join(keys), role="setting", op="==", value=v, line=line, **more))
    if suffix in (".json", ".toml"):
        try: data = json.loads(text) if suffix == ".json" else tomllib.loads(text)
        except (ValueError, RecursionError): return None
        places = {}
        for n, l in enumerate(lines, 1):
            for m in re.finditer(r"([\w.$-]+)[\"']?\s*[:=]\s*(-?\d+(?:\.\d+)?)(?![\w.])", l):
                places.setdefault((m[1], float(m[2])), []).append(n)
        def walk(x, keys):
            if isinstance(x, dict):
                for k, y in x.items(): walk(y, keys+[str(k)])
            elif isinstance(x, list):
                for i, y in enumerate(x[:200]): walk(y, keys+[str(i)])
            elif type(x) in (int, float) and keys:
                at = places.get((keys[-1], float(x))) or [0]
                put(keys, x, at.pop(0) if len(at) > 1 else at[0], weak=any(k.isdigit() for k in keys))
        walk(data, [])
    elif suffix in (".yaml", ".yml"):
        stack = []
        for n, l in enumerate(lines, 1):
            m = re.match(r"^(\s*)(- )?[\"']?([\w./-]+)[\"']?\s*:\s*(.*?)\s*(?:#.*)?$", l)
            if not m: continue
            depth = len(m[1])+(2 if m[2] else 0)
            while stack and stack[-1][0] >= depth: stack.pop()
            stack.append((depth, m[3], bool(m[2])))
            if re.fullmatch(r"-?\d+(\.\d+)?", m[4]): put([k for _, k, _ in stack], float(m[4]) if "." in m[4] else int(m[4]), n, weak=any(x for _, _, x in stack))
    else:
        group = []
        for n, l in enumerate(lines, 1):
            if m := re.match(r"\s*\[([^\]]+)\]", l): group = [m[1]]
            elif m := re.match(r"\s*(?:export )?([\w.-]+)\s*[=:]\s*[\"']?(-?\d+(?:\.\d+)?)[\"']?\s*(?:[#;].*)?$", l): put(group+[m[1]], float(m[2]) if "." in m[2] else int(m[2]), n)
    return finish(path, rows)


def read(path, text):
    """None when the file cannot be parsed. An empty list when it holds no number."""
    if len(text) > 1_000_000 or path.endswith(".d.ts"):
        return [] if path.endswith(".d.ts") else None
    reader = python if path.endswith(".py") else script if path.endswith(web.WEB) else settings if path.endswith(SETTINGS) else None
    try:
        return reader(path, text) if reader else []
    except (RecursionError, IndexError, KeyError, ValueError, OverflowError, ZeroDivisionError):
        return None


LONG = dict(month=(28, 31), year=(365, 366))


def same(a, ua, b, ub):
    """True, False, or None when the units do not allow a comparison."""
    eq = lambda x, y: abs(x-y) <= 1e-9*max(1, abs(x), abs(y))
    if ub == "cent" and ua in MONEY:
        return eq(a*100, b)
    if ua == ub or not ua or not ub:
        if eq(a, b):
            return True
        return "percent" in (ua, ub) and (eq(a, b*100) or eq(a*100, b))
    if {ua, ub} == {"month", "year"}:
        return eq(a*(12 if ua == "year" else 1), b*(12 if ub == "year" else 1))
    if (ua in LONG) != (ub in LONG) and SIZE.get(ub if ua in LONG else ua, ("",))[0] == "t":
        # A month has 28 to 31 days and a year 365 or 366. One year is 365 days, and it is certainly not 180.
        (n, long), (m, unit) = ((a, ua), (b, ub)) if ua in LONG else ((b, ub), (a, ua))
        days = m*SIZE[unit][1]/86400
        return n*LONG[long][0]-1e-9 <= days <= n*LONG[long][1]+1e-9
    fa, fb = SIZE.get(ua), SIZE.get(ub)
    if fa and fb and fa[0] == fb[0]:
        if eq(a*fa[1], b*fb[1]):
            return True
        # 10 MB is written as 10_000_000 as often as 10 * 1024 * 1024
        return fa[0] == "b" and eq(a*1000**("byte kb mb gb".split().index(ua)), b*1000**("byte kb mb gb".split().index(ub)))
    return None


def guess_unit(a, ua, b):
    """The unit in which an unmarked number of the code would equal the page, if there is one."""
    return next((u for u in ("ms", "second", "minute", "hour", "day", "week", "month", "cent", "byte", "kb") if u != ua and same(a, ua, b, u)), None) if ua else None


def limit(op, value):
    """One form for a whole-number limit, so that < 15 and <= 14 are the same."""
    if type(value) is int and op in ("<", ">"):
        return ("<=", value-1) if op == "<" else (">=", value+1)
    return op, value


def border(page, code):
    """True when the page and the code draw the line in different places, although they write the same number. None when nobody can tell."""
    (a, x), (b, y) = limit(*page), limit(*code)
    if a not in ("<=", ">=") or b not in ("<=", ">=") or type(x) is not int or type(y) is not int:
        return None
    # Code may test the opposite side: `if age < 18: refuse` keeps the rule "at least 18".
    other = (">=", y+1) if b == "<=" else ("<=", y-1)
    return (a, x) not in ((b, y), other)


def find(rows, function, variable):
    """The one number that `variable` is compared with inside `function`, directly or through a name at the top of the file."""
    last = lambda scope: re.split(r"[.]", scope)[-1]
    clean = lambda key: key.removeprefix("this.").removeprefix("self.")
    found = [r for r in rows if r["sure"] and (r["role"] == "comparison" and last(r["scope"]) == function and clean(r["key"]) == variable
             or any(last(s) == function and clean(e or "") == variable for s, e, *_ in r.get("used", ())))]
    return found[0] if len(found) == 1 else None
