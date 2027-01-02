"""Find what is connected and say why. Every link is read from the source and never counts as approval.

`outline` reads one Python file on its own, so unchanged files are not parsed again. `resolve` then joins all
outlines. Anything ambiguous, such as a name that is assigned twice, gives no link instead of a guess.
"""
import ast
from collections import defaultdict
import json
from pathlib import PurePosixPath
import re
import warnings

from . import web
from .features import identifier
from .inference import config_keys

# Raise this when an outline would hold different facts for the same file.
REVISION = 3
DEPTH = 6
# Method names so common that one definition in the project proves nothing.
NOISE = set(dir(dict) + dir(list) + dir(str) + dir(set) + dir(bytes)) | set(
    "read write close open run start stop send receive put post delete patch main setup update load save name next flush seek tell group match "
    "search commit connect execute cursor fetch filter parse render request response submit result cancel wait acquire release".split())
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPE = (*FUNCTION, ast.ClassDef, ast.Lambda)


def dotted(e, depth=0):
    """Write an expression such as Cls().run as text, or None when it is anything else."""
    if depth > DEPTH:
        return None
    if isinstance(e, ast.Name):
        return e.id
    if isinstance(e, ast.Attribute):
        left = dotted(e.value, depth+1)
        return left and left + "." + e.attr
    if isinstance(e, ast.Call):
        left = dotted(e.func, depth+1)
        return left and left + "()"
    return None


def annotation(e):
    if isinstance(e, ast.Constant) and isinstance(e.value, str):
        return e.value if re.fullmatch(r"[A-Za-z_][\w.]{0,120}", e.value) else None
    return dotted(e) if isinstance(e, (ast.Name, ast.Attribute)) else None


def imported(stmt, package):
    """Local name to (module, member). None when the statement cannot be read safely."""
    if isinstance(stmt, ast.Import):
        return {a.asname or a.name.split(".")[0]: [a.name if a.asname else a.name.split(".")[0], ""] for a in stmt.names}
    base = []
    if stmt.level:
        if stmt.level > len(package):
            return {}
        base = package[:len(package)-stmt.level+1]
    module = ".".join([*base, *([stmt.module] if stmt.module else [])])
    return {a.asname or a.name: [("/" if stmt.level else "")+module, a.name] for a in stmt.names if a.name != "*"}


def outline(origin, text):
    """Facts about one file: imports, classes, functions and what each function calls."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None
    package = list(PurePosixPath(origin.partition("/")[2]).parts[:-1])
    names, classes, functions = defaultdict(list), {}, []

    def bind(target, into, kind="value"):
        for n in ast.walk(target):
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                into[n.id].append(kind)

    def scan(body, bound, calls, loads, reads, uses, nested):
        """Visit one scope without entering the functions and classes inside it."""
        stack = list(body)
        while stack:
            n = stack.pop()
            if isinstance(n, FUNCTION):
                nested.append(n)
                bound[n.name].append("def")
                stack.extend([*n.decorator_list, *n.args.defaults, *(d for d in n.args.kw_defaults if d)])
                continue
            if isinstance(n, ast.ClassDef):
                bound[n.name].append("class")
                stack.extend(n.decorator_list)
                continue
            if isinstance(n, ast.Lambda):
                # Its parameters hide outer names in the whole function, which can only lose a link.
                for a in [*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs, *(v for v in (n.args.vararg, n.args.kwarg) if v)]:
                    bound[a.arg] += ["value", "lambda"]
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for k, v in imported(n, package).items():
                    bound[k].append(v)
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Call):
                made = dotted(n.value)
                bound[n.targets[0].id].append("="+made if made else "value")
                stack.append(n.value)
                continue
            elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                bound[n.id].append("value")
            elif isinstance(n, ast.ExceptHandler) and n.name:
                bound[n.name].append("value")
            elif isinstance(n, (ast.Global, ast.Nonlocal)):
                for k in n.names:
                    bound[k] += ["value", "value"]
            elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
                bound[n.name].append("value")
            if isinstance(n, ast.Call):
                ref = dotted(n.func)
                if ref:
                    calls.append(ref)
                for a in [*n.args, *(k.value for k in n.keywords)]:
                    ref = dotted(a) if isinstance(a, (ast.Name, ast.Attribute)) else None
                    if ref:
                        uses.append(ref)
                field = n.args[0] if n.args and dotted(n.func) in ("os.getenv", "os.environ.get", "getenv", "environ.get") else None
            elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load) and dotted(n.value) in ("os.environ", "environ"):
                field = n.slice
            else:
                field = None
            if isinstance(field, ast.Constant) and isinstance(field.value, str):
                reads.append(field.value)
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                ref = dotted(n)
                if ref and ref.startswith("self."):
                    loads.append(ref)
            stack.extend(ast.iter_child_nodes(n))

    def function(f, cls, parent):
        bound, calls, loads, reads, uses, nested = defaultdict(list), [], [], [], [], []
        args = [*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs]
        for a in args:
            kind = annotation(a.annotation) if a.annotation else None
            bound[a.arg].append(":"+kind if kind else "value")
        for a in (f.args.vararg, f.args.kwarg):
            if a:
                bound[a.arg].append("value")
        static = any(dotted(d) == "staticmethod" for d in f.decorator_list)
        owner = args[0].arg if cls and args and not static else None
        scan(f.body, bound, calls, loads, reads, uses, nested)
        number = len(functions)
        functions.append(dict(name=f.name, line=f.lineno, cls=cls, parent=parent, me=owner, bound={k: v[0] if all(i == v[0] for i in v) else "value" for k, v in bound.items()},
                              calls=sorted(set(calls)), loads=sorted(set(loads)), uses=sorted(set(uses)), reads=sorted(set(reads))))
        for g in nested:
            function(g, None, number)

    def klass(c, prefix):
        label = prefix + c.name
        item = classes.setdefault(label, dict(bases=[b for b in map(dotted, c.bases) if b], methods={}, attrs={}, twice=label in classes))
        for s in c.body:
            if isinstance(s, FUNCTION):
                number = len(functions)
                function(s, label, None)
                item["methods"][s.name] = [s.lineno, "property" if any(dotted(d) in ("property", "cached_property", "functools.cached_property") for d in s.decorator_list) else ""]
                # self.queue = Queue() gives the attribute a type when it is assigned once.
                for n in ast.walk(s):
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, (ast.AnnAssign, ast.AugAssign)) else []
                    for t in targets:
                        if isinstance(t, ast.Attribute) and dotted(t) == f"{functions[number]['me']}.{t.attr}":
                            made = dotted(n.value) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) else None
                            item["attrs"][t.attr] = made if made and t.attr not in item["attrs"] else None
            elif isinstance(s, ast.ClassDef):
                klass(s, label+".")

    try:
        top, calls, loads, reads, uses, nested = names, [], [], [], [], []
        scan(tree.body, top, calls, loads, reads, uses, nested)
        for f in nested:
            function(f, None, None)
        for s in tree.body:
            if isinstance(s, ast.ClassDef):
                klass(s, "")
    except RecursionError:
        return None
    lines = {f["name"]: f["line"] for f in functions if f["cls"] is None and f["parent"] is None}
    # LIMIT = 30 at the top of a file, assigned once. A rule check reads it through the name.
    numbers = {s.targets[0].id: [s.value.value, s.lineno] for s in tree.body if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)
               and isinstance(s.value, ast.Constant) and type(s.value.value) is int and len(names[s.targets[0].id]) == 1}
    return dict(names={k: v[0] if len(v) == 1 else "value" for k, v in top.items()}, top=lines, numbers=numbers, classes=classes, functions=functions,
                module=dict(calls=sorted(set(calls)), uses=sorted(set(uses)), reads=sorted(set(reads))))


def module_names(origin):
    """Importable names for a file, most specific first."""
    path = PurePosixPath(origin.partition("/")[2]).with_suffix("")
    parts = (path.parent if path.name == "__init__" else path).parts
    return [".".join(parts[i:]) for i in range(len(parts)) if i == 0 or parts[i-1] in ("src", "lib", "python")] or [""]


class Project:
    """Resolve names across the outlines of one repository."""
    def __init__(self, outlines, keys):
        self.files, self.keys = outlines, keys
        owners = defaultdict(set)
        for origin in outlines:
            for name in module_names(origin):
                owners[name].add(origin)
        self.modules = {k: next(iter(v)) for k, v in owners.items() if len(v) == 1}
        self.exact = {module_names(o)[0]: o for o in outlines}
        self.prefixes = {".".join(k.split(".")[:i+1]) for k in owners for i in range(k.count(".")+1)}
        self.method_ids = defaultdict(set)
        for origin, file in outlines.items():
            for cls in file["classes"].values():
                for name, (line, _) in cls["methods"].items():
                    self.method_ids[name].add(self.key(origin, line, name))

    def key(self, origin, line, name):
        return self.keys.get((origin, line, name))

    def module(self, name):
        if name.startswith("/"):
            return self.exact.get(name[1:])
        return self.modules.get(name)

    def member(self, origin, name, depth=0):
        """A module-level name as ("func", id), ("class", origin, label) or ("module", name)."""
        file = self.files.get(origin)
        if file is None or depth > DEPTH:
            return None
        held = file["names"].get(name)
        if held == "def":
            found = self.key(origin, file["top"].get(name), name)
            return ("func", found) if found else None
        if held == "class":
            return ("class", origin, name) if name in file["classes"] and not file["classes"][name]["twice"] else None
        if isinstance(held, list):
            return self.load(held, depth+1)
        return None

    def load(self, held, depth=0):
        module, name = held
        if not name:
            return ("module", module) if module in self.prefixes else None
        plain = module.lstrip("/")
        inner = (module + "." if plain else module) + name
        owner = self.module(module)
        found = self.member(owner, name, depth) if owner else None
        return found or (("module", inner) if inner.lstrip("/") in self.prefixes else None)

    def method(self, cls, name, seen=()):
        """The method and the class that defines it, following bases in order."""
        _, origin, label = cls
        if cls in seen or len(seen) > DEPTH:
            return None
        item = self.files[origin]["classes"][label]
        if name in item["methods"]:
            line, kind = item["methods"][name]
            found = self.key(origin, line, name)
            return (found, kind) if found else None
        for base in item["bases"]:
            above = self.walk(base, lambda n: self.member(origin, n), origin)
            if above and above[0] == "class":
                found = self.method(above, name, (*seen, cls))
                if found:
                    return found
        return None

    def attribute(self, cls, name, seen=()):
        _, origin, label = cls
        if cls in seen or len(seen) > DEPTH:
            return None
        item = self.files[origin]["classes"][label]
        made = item["attrs"].get(name)
        if name in item["attrs"]:
            return self.walk(made, lambda n: self.member(origin, n), origin) if made else None
        for base in item["bases"]:
            above = self.walk(base, lambda n: self.member(origin, n), origin)
            if above and above[0] == "class":
                return self.attribute(above, name, (*seen, cls))
        return None

    def walk(self, ref, first, origin):
        """Follow a dotted reference. Returns func, class, object, module or nothing."""
        parts = ref.split(".")
        at = None
        for n, part in enumerate(parts):
            called = part.endswith("()")
            name = part.rstrip("()")
            if n == 0:
                at = first(name)
            elif at and at[0] == "module":
                inner = at[1]+"."+name
                owner = self.module(at[1])
                at = (self.member(owner, name) if owner else None) or (("module", inner) if inner.lstrip("/") in self.prefixes else None)
            elif at and at[0] in ("class", "object"):
                found = self.method(("class", *at[1:]), name)
                at = ("func", found[0], found[1]) if found else self.attribute(("class", *at[1:]), name)
            else:
                return None
            if called:
                at = ("object", *at[1:]) if at and at[0] == "class" else None
        return at


def resolve(outlines, keys, files, settings):
    """Yield (source, relation, target, basis, confidence) for every Python file in one repository."""
    project, out = Project(outlines, keys), {}

    def add(a, rel, b, basis, conf):
        if a and b and a != b and out.get((a, rel, b), ("", 0))[1] < conf:
            out[a, rel, b] = (basis, conf)

    for origin, file in outlines.items():
        functions = file["functions"]

        def lookup(number):
            """Names as one function sees them: its own, then those around it, then the module."""
            def first(name):
                at = number
                while at is not None:
                    f = functions[at]
                    if f["cls"] and name == f["me"] and f["bound"].get(name) in ("value", None):
                        return ("object", origin, f["cls"]) if f["cls"] in file["classes"] else None
                    held = f["bound"].get(name)
                    if held is not None:
                        if held == "def":
                            inner = [g for g in functions if g["parent"] == at and g["name"] == name]
                            return ("func", project.key(origin, inner[0]["line"], name)) if len(inner) == 1 else None
                        if isinstance(held, list):
                            return project.load(held)
                        if held[:1] in ("=", ":"):
                            made = project.walk(held[1:], lambda n: first_outer(at, n), origin)
                            if made and made[0] == ("object" if held[0] == "=" else "class"):
                                return ("object", *made[1:])
                        return None
                    at = f["parent"]
                return project.member(origin, name)

            def first_outer(at, name):
                # The value of an assignment is read with the names of the same function, except itself.
                held = functions[at]["bound"].get(name)
                if isinstance(held, list):
                    return project.load(held)
                return None if held is not None else project.member(origin, name)
            return first

        def connect(source, item, first, me=None):
            for ref in item["calls"]:
                if ref.startswith("super()."):
                    name = ref.split(".")[1]
                    if me and "." not in ref[len("super()."):]:
                        for base in file["classes"][me]["bases"]:
                            above = project.walk(base, lambda n: project.member(origin, n), origin)
                            found = project.method(above, name) if above and above[0] == "class" else None
                            if found:
                                add(source, "possible_call", found[0], "super", .9)
                                break
                    continue
                at = project.walk(ref, first, origin)
                if at and at[0] == "func":
                    add(source, "possible_call", at[1], "call", 1)
                elif at and at[0] == "class":
                    made = project.method(at, "__init__")
                    if made:
                        add(source, "possible_call", made[0], "creates", .8)
                elif at is None and "." in ref:
                    name = ref.rsplit(".", 1)[1]
                    root = ref.split(".")[0].rstrip("()")
                    # A method on an unknown object. Only a rare name with one definition is worth suggesting.
                    if name.isidentifier() and name not in NOISE and len(name) >= 6 and not isinstance(file["names"].get(root), list):
                        only = project.method_ids.get(name, ())
                        if len(only) == 1:
                            add(source, "possible_call", next(iter(only)), "only method with this name", .5)
            for ref in item["uses"]:
                at = project.walk(ref, first, origin)
                if at and at[0] == "func":
                    add(source, "possible_call", at[1], "passed as a value", .7)
            for ref in item.get("loads", ()):
                at = project.walk(ref, first, origin)
                if at and at[0] == "func" and len(at) > 2 and at[2] == "property":
                    add(source, "possible_call", at[1], "call", 1)
            for name in item["reads"]:
                if len(settings.get(name, ())) == 1:
                    add(source, "reads_config_key", next(iter(settings[name])), "setting", 1)

        for number, f in enumerate(functions):
            source = project.key(origin, f["line"], f["name"])
            connect(source, f, lookup(number), f["cls"])
            if f["parent"] is not None:
                add(project.key(origin, functions[f["parent"]]["line"], functions[f["parent"]]["name"]), "contains", source, "inside", 1)
        connect(files.get(origin), file["module"], lambda name: project.member(origin, name))
        for label, cls in file["classes"].items():
            for name, (line, _) in cls["methods"].items():
                for base in cls["bases"]:
                    above = project.walk(base, lambda n: project.member(origin, n), origin)
                    found = project.method(above, name) if above and above[0] == "class" else None
                    if found:
                        add(project.key(origin, line, name), "overrides", found[0], "overrides", .9)
                        break
    return [(*k, *v) for k, v in out.items()]


def python_links(db, batch, nodes, usable):
    """Outline changed files, then resolve each repository on its own."""
    known = {r[0]: (r[1], r[2]) for r in db.execute("SELECT origin,rev,data FROM outline")} if usable else {}
    groups, scripts, fresh = defaultdict(dict), defaultdict(dict), []
    for origin, (text, rev) in batch.items():
        script = origin.endswith(web.WEB)
        if (script or origin.endswith(".py")) and origin.startswith(("repo/", "repo@")):
            if known.get(origin, ("",))[0] == rev:
                data = known[origin][1]
            else:
                data = json.dumps(web.outline(text) if script else outline(origin, text), separators=(",", ":"))
                fresh.append((origin, rev, data))
            found = json.loads(data)
            if found:
                (scripts if script else groups)[origin.partition("/")[0]][origin] = found
    db.executemany("INSERT OR REPLACE INTO outline VALUES(?,?,?)", fresh)
    db.executemany("DELETE FROM outline WHERE origin=?", [(k,) for k in known if k not in batch])
    keys, files, settings = {}, {}, defaultdict(lambda: defaultdict(set))
    for key, kind, name, body, origin, line in nodes:
        if key.endswith("~part"):
            continue
        if kind in ("symbol", "test"):
            keys[origin, line, name] = key
        elif kind == "file" and origin.startswith(("repo/", "repo@")):
            files[origin] = key
            if not origin.endswith((".py", *web.WEB)):
                for field in config_keys(origin, batch[origin][0] if origin in batch else body):
                    if re.fullmatch(r"[A-Z][A-Z0-9_]{3,}", field):
                        settings[origin.partition("/")[0]][field].add(key)
    return [*(x for alias, outlines in groups.items() for x in resolve(outlines, keys, files, settings[alias])), *(x for outlines in scripts.values() for x in web.links(outlines, keys))]


MARKED = re.compile(r"`{1,2}([A-Za-z_][\w.]*)(?:\(\))?`{1,2}|(?<![\w.])([A-Za-z_][\w.]*)\(\)|(?<![\w./-])((?:[A-Za-z_]\w*\.)+[A-Za-z_]\w*)(?![\w/-])")


def files_named(text):
    """Code files that a text writes by name, such as src/simulation.js."""
    return set(re.findall(r"(?<![\w./:@-])(?:[\w@-][\w.@-]*/)*[\w@-][\w.-]*\.(?:py|java|[cm]?[jt]sx?|go|rs|sql)\b(?!/)", text))


def mentioned(text):
    """Names that a text writes as code. A plain English word is never one of them."""
    out = {next(g for g in m.groups() if g) for m in MARKED.finditer(text)}
    return out | {n for n in re.findall(r"(?<![\w.])[A-Za-z_]\w{2,}", text) if identifier(n) or re.fullmatch(r"_[A-Za-z]\w*[A-Za-z0-9]", n)}


WHY = {"possible_call": ("calls", "is called by"), "overrides": ("replaces the method of its base class", "is replaced by"), "contains": ("contains", "is inside"),
       "names": ("names", "is named in"), "names_file": ("names the file of", "is in a file named in"), "mentions": ("refers to", "is referred to by"), "links_to": ("links to", "is linked from"),
       "changed": ("led to a commit that changed", "was changed in a commit for"),
       "reads_config_key": ("reads the setting", "is read by"), "part_of": ("is part of", "has the part"), "governs": ("governs", "is governed by")}


def reason(rel, forward):
    """Fixed words only. Titles from documents are shown apart, so text can never pose as a reason."""
    if rel.startswith("possible_event:"):
        return "sends an event to" if forward else "receives an event from"
    return WHY.get(rel, ("is related to", "is related to"))[0 if forward else 1]
