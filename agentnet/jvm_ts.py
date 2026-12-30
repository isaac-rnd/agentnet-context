"""Bounded source-level call resolution for Java and TypeScript. No compilation."""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath
import posixpath
import re

EXT = (".java", ".ts", ".tsx")
LEXEMES = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?(?:\*/|$)|"""
    r"""(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"""
    r"""|[a-zA-Z_$][\w$]*|=>|\S""")
NAME = re.compile(r"[A-Za-z_$][\w$]*")
CONTROL = {"if", "for", "while", "switch", "catch", "synchronized", "try", "else", "new", "return"}


@dataclass
class Function:
    name: str
    start: int
    end: int
    args: int
    body: int
    last: int
    exported: bool
    static: bool


class Unit:
    def __init__(self, path, source):
        self.path = path
        self.java = path.endswith(".java")
        self.source = source
        self.lines = [m.start() for m in re.finditer("\n", source)]
        self.words, self.offsets, self.matches = [], [], {}
        self.package, self.imports, self.functions = "", [], []
        stack = []
        for token in LEXEMES.finditer(source):
            word = token[0]
            if word.startswith(("//", "/*")):
                continue
            i = len(self.words)
            self.words.append(word)
            self.offsets.append(token.start())
            if word in ("(", "{", "["):
                stack.append((word, i))
            elif word in (")", "}", "]"):
                if not stack or stack[-1][0] != {")":"(", "}":"{", "]":"["}[word]:
                    return
                self.matches[stack.pop()[1]] = i
        if stack:
            return
        self.parse()

    def line(self, i):
        return bisect_right(self.lines, self.offsets[i]) + 1

    def parse(self):
        w = self.words
        i = depth = start = 0
        while i < len(w):
            if not depth and w[i] in ("package", "import"):
                end = i + 1
                while end < len(w) and w[end] != ";":
                    if not self.java and w[end].startswith(("'", '"')):
                        end += 1
                        break
                    end += 1
                if w[i] == "package":
                    self.package = "".join(w[i+1:end])
                else:
                    self.imports.append(w[i+1:end])
                i = start = end
                continue
            if w[i] == "(" and i in self.matches:
                before = w[start:i] if i - start <= 256 else []
                after = self.matches[i] + 1
                if after < len(w) and w[after] in ("throws", ":"):
                    while after < len(w) and w[after] not in ("{", ";", "=>", "}"):
                        after += 1
                arrow = after < len(w) and w[after] == "=>" and "const" in before
                if arrow:
                    after += 1
                java = self.java and depth == 1 and len(before) >= 2
                ts = not self.java and depth == 0 and ("function" in before or arrow)
                if (java or ts) and after < len(w) and before:
                    name = before[before.index("const")+1] if arrow and before[-1] != "const" else before[-1]
                    block = w[after] == "{"
                    if (NAME.fullmatch(name) and name not in CONTROL and (block or arrow)
                            and (not java or "=" not in before)):
                        last = self.matches[after] if block else after
                        while not block and last + 1 < len(w) and w[last] != ";":
                            if self.line(last + 1) > self.line(last) and w[last+1] in ("export", "const", "function"):
                                break
                            last += 1
                        self.functions.append(Function(name, self.line(start), self.line(last), i,
                            after, last, "export" in before, "static" in before))
                        i = start = last + 1
                        continue
                i = self.matches[i] + 1
                continue
            if w[i] in ("{", "}", ";"):
                depth += int(w[i] == "{") - int(w[i] == "}")
                start = i + 1
            i += 1

    def targets(self, units, classes):
        """Collect local aliases, suppressing duplicate or unresolved imports."""
        names = defaultdict(list)
        for part in self.imports:
            if self.java:
                static = part[:1] == ["static"]
                target = "".join(part[1:] if static else part)
                owner, _, member = target.rpartition(".") if static else (target, "", "")
                names[target.split(".")[-1]].append((classes.get(owner, []), member))
            elif len(part) >= 5 and part[0] == "{" and part[-2] == "from" and part[-1][1:2] == ".":
                base = posixpath.normpath(posixpath.join(posixpath.dirname(self.path), part[-1][1:-1]))
                if base.endswith(".js"):
                    base = base[:-3]
                candidates = [p for p in (base, base+".ts", base+".tsx", base+"/index.ts",
                                           base+"/index.tsx") if p in units and not units[p].java]
                for item in " ".join(part[1:-3]).split(","):
                    pair = item.strip().split()
                    if len(pair) == 1 or (len(pair) == 3 and pair[1] == "as"):
                        names[pair[-1]].append((candidates, pair[0]))
        return {k: v[0] for k,v in names.items() if len(v) == 1}


def definitions(path, text):
    functions = Unit(path, text).functions
    # IDs are line-based. Leave indistinguishable overloads as file evidence.
    counts = Counter((f.start, f.name) for f in functions)
    return [(f.start, f.end, f.name) for f in functions if counts[f.start, f.name] == 1]


def dependencies(batch, nodes):
    keys = {(origin, name, line): key for key, kind, name, _, origin, line in nodes
            if kind in ("symbol", "test") and not key.endswith("~part")}
    units = {origin: Unit(origin, body) for origin, (body, _) in batch.items()
             if origin.startswith(("repo/", "repo@")) and origin.endswith(EXT)}
    methods = defaultdict(list)
    classes = defaultdict(lambda: defaultdict(list))
    for path, unit in units.items():
        if unit.java:
            owner = PurePosixPath(path).stem
            classes[path.partition("/")[0]][".".join(filter(None, (unit.package, owner)))].append(path)
        for fn in unit.functions:
            methods[path, fn.name].append(fn)
    for path, unit in units.items():
        repo = path.partition("/")[0]
        names = unit.targets(units, classes[repo])
        w = unit.words
        for fn in unit.functions:
            src = keys.get((path, fn.name, fn.start))
            if not src:
                continue
            params = w[fn.args+1:unit.matches[fn.args]]
            body = w[fn.body:fn.last+1]
            shadowed = set(params)
            shadowed.update(body[i+1] for i, t in enumerate(body[:-1])
                            if t in ("const", "let", "var", "function", "class"))
            for i, word in enumerate(body[:-1]):
                if body[i+1] != "(" or not NAME.fullmatch(word) or word in CONTROL:
                    continue
                qualified = i >= 2 and body[i-1] == "."
                ref = body[i-2] if qualified else word
                if (ref in shadowed or (qualified and (not unit.java or i >= 3 and body[i-3] == "."))
                        or (ref in names and (path, ref) in methods)):
                    continue
                if not qualified and i and body[i-1] in ("new", "."):
                    continue
                if ref in names:
                    targets, imported = names[ref]
                    if qualified == bool(imported):
                        continue
                elif qualified:
                    targets = classes[repo].get(".".join(filter(None, (unit.package, ref))), [])
                    imported = ""
                else:
                    targets, imported = [path], word
                if len(targets) != 1 or targets[0].partition("/")[0] != repo:
                    continue
                target = targets[0]
                matches = methods.get((target, imported or word), [])
                if len(matches) != 1:
                    continue
                other = matches[0]
                if target != path and not (other.static if unit.java else other.exported):
                    continue
                dst = keys.get((target, other.name, other.start))
                if dst and src != dst:
                    yield src, "possible_call", dst
