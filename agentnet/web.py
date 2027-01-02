"""Read JavaScript and TypeScript without running them: functions, methods, components, tests and what they call.

This is a tokenizer with a few rules, not a compiler. What it cannot resolve to one place is left out or marked as a guess.
"""
from collections import defaultdict
import posixpath
import re

WEB = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
TOKEN = re.compile(r"""//[^\n]*|/\*[\s\S]*?(?:\*/|$)|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|[A-Za-z_$][\w$]*|\d[\w.]*|=>|\?\.|\.\.\.|[=!]==?|[<>]=|\s+|.""")
REGEX = re.compile(r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*")
NAME = re.compile(r"[A-Za-z_$][\w$]*")
OPEN, CLOSE = {"(": ")", "{": "}", "[": "]"}, {")", "}", "]"}
CONTROL = set("if for while switch catch try else new return typeof await yield do with in of void delete throw case super import export function class const let var".split())
BLOCKS = {"if", "for", "while", "switch", "with", "function"}
MODIFIER = set("async static get set public private protected readonly override abstract export default declare * accessor".split())
TESTS = {"it", "test", "specify"}
GROUPS = {"describe", "suite", "context"}
# Methods of the language and the browser. A call to one of these says nothing about the project.
BUILTIN = set("""map filter forEach reduce find some every push pop shift slice splice join split replace includes indexOf concat sort reverse keys values entries
 get set has add delete clear then catch finally call apply bind toString valueOf trim test exec match log warn error info debug stringify parse assign create
 addEventListener removeEventListener querySelector appendChild remove append setAttribute getAttribute preventDefault stopPropagation emit next send json status
 end write read close open on off once use render update start stop init reset run load save connect disconnect destroy dispose resume pause fetch request""".split())


def template(text, i):
    """End of a template string that may hold code with more template strings."""
    i += 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == "`":
            return i+1
        elif text.startswith("${", i):
            depth, i = 1, i+2
            while i < len(text) and depth:
                if text[i] == "`":
                    i = template(text, i)
                    continue
                depth += (text[i] == "{") - (text[i] == "}")
                i += 1
        else:
            i += 1
    return i


class File:
    def __init__(self, text):
        self.words, self.line, self.match = [], [], {}
        self.found, self.imports, self.classes, self.bases = [], {}, {}, {}
        i, line, stack = 0, 1, []
        while i < len(text):
            last = self.words[-1] if self.words else ""
            if text[i] == "`":
                end = template(text, i)
                word = text[i:end]
            else:
                m = (REGEX.match(text, i) if text[i] == "/" and (not last or last in "(,=:[!&|?{;" or last in ("return", "=>", "==", "===", "!=", "!==", "typeof", "case")) else None) or TOKEN.match(text, i)
                word, end = m[0], m.end()
            if not word.isspace() and not word.startswith(("//", "/*")):
                n = len(self.words)
                self.words.append(word)
                self.line.append(line)
                if word in OPEN:
                    stack.append((word, n))
                elif word in CLOSE:
                    # Text between tags may hold a lone bracket. Close the nearest partner and go on.
                    for k in range(len(stack)-1, max(-1, len(stack)-4), -1):
                        if OPEN[stack[k][0]] == word:
                            self.match[stack[k][1]] = n
                            del stack[k:]
                            break
            line += word.count("\n")
            i = end
        self.size = len(self.words)
        self.block(0, self.size, "module", "")

    def at(self, i):
        return self.words[i] if 0 <= i < self.size else ""

    def skip_type(self, i):
        """From a colon after the parameters to the body or the arrow."""
        i += 1
        while i < self.size:
            word = self.at(i)
            if word in ("=>", ";") or self.line[i] > self.line[i-1] and word in ("export", "function", "const", "class", "abstract", "declare", "interface") or word == "{" and self.at(i-1) not in (":", "|", "&", "<", ",", "=>"):
                return i
            i = self.match.get(i, i)+1
        return i

    def body(self, i):
        """(start, end) of a function body whose parameter list opens at i, or None."""
        after = self.match.get(i, self.size)+1
        if self.at(after) == ":":
            after = self.skip_type(after)
        if self.at(after) == "{" and after in self.match:
            return after, self.match[after], False
        if self.at(after) == "=>":
            return self.arrow(after)
        return None

    def arrow(self, i):
        i += 1
        if self.at(i) == "{" and i in self.match:
            return i, self.match[i], True
        start = i
        while i < self.size and self.at(i) not in (",", ";", ")", "}", "]"):
            if i > start and self.line[i] > self.line[i-1] and self.at(i) in ("const", "let", "var", "export", "function", "class", "import"):
                break
            i = self.match.get(i, i)+1
        return start, max(start, i-1), True

    def function(self, i, end):
        """A function that starts at i: (name, body start, body end), for `function f(`, `(a) =>`, `a =>`, each maybe async."""
        if self.at(i) == "async" and self.at(i+1) != "=>":
            i += 1
        if self.at(i) == "function":
            i += 1 + (self.at(i+1) == "*")
            name = ""
            if NAME.fullmatch(self.at(i)):
                name, i = self.at(i), i+1
            i = self.generics(i)
            found = self.body(i) if self.at(i) == "(" else None
            return (name, *found[:2]) if found else None
        i = self.generics(i)
        if self.at(i) == "(":
            found = self.body(i)
            return ("", *found[:2]) if found and found[2] else None
        if NAME.fullmatch(self.at(i)) and self.at(i+1) == "=>":
            return ("", *self.arrow(i+1)[:2])
        return None

    def generics(self, i):
        if self.at(i) == "<":
            depth = 0
            for k in range(i, min(self.size, i+200)):
                depth += (self.at(k) == "<") - (self.at(k) == ">")
                if not depth:
                    return k+1
        return i

    def value(self, i, end):
        """A function given as a value, also inside a wrapper such as memo(...) or forwardRef(...)."""
        found = self.function(i, end)
        if found:
            return found
        k = i
        while NAME.fullmatch(self.at(k)) and self.at(k) not in CONTROL and self.at(k+1) == ".":
            k += 2
        if NAME.fullmatch(self.at(k)) and self.at(k) not in CONTROL:
            k = self.generics(k+1)
            if self.at(k) == "(" and k in self.match:
                inner = self.function(k+1, self.match[k])
                if inner:
                    return inner[0], inner[1], self.match[k]
        return None

    def keep(self, name, first, start, last, owner=""):
        if NAME.fullmatch(name):
            self.found.append(dict(name=name, line=self.line[first], end=self.line[last], body=(start, last), head=first, owner=owner))

    def block(self, i, end, kind, owner):
        """Read one level: a module, a class body or an object. Functions inside functions belong to the outer one."""
        first = i
        while i < end:
            word = self.at(i)
            before = self.at(i-1)
            fresh = i == first or before in (";", "}", "{", ",") or self.line[i] > self.line[i-1]
            if fresh or before in MODIFIER:
                head = i
                while head > first and self.at(head-1) in MODIFIER and self.at(head-1) != ";":
                    head -= 1
            if word == "import" and kind == "module" and self.at(i+1) not in ("(", "."):
                i = self.imported(i)
                continue
            if word == "class" and (NAME.fullmatch(self.at(i+1)) or self.at(i+1) == "{"):
                name = self.at(i+1) if self.at(i+1) not in ("{", "extends") else ""
                k = self.generics(i+1 + bool(name))
                while k < end and self.at(k) != "{":
                    if self.at(k) == "extends" and NAME.fullmatch(self.at(k+1)):
                        self.bases[name] = self.at(k+1)
                    k = self.generics(k) if self.at(k) == "<" and self.generics(k) != k else self.match.get(k, k)+1
                if k in self.match:
                    self.classes.setdefault(name, self.line[i])
                    self.block(k+1, self.match[k], "class", name)
                    i = self.match[k]+1
                    continue
            if word == "function" or word == "async" and self.at(i+1) == "function":
                found = self.function(i, end)
                if found:
                    self.keep(found[0] or "default", head if fresh or before in MODIFIER else i, found[1], found[2], owner if kind == "object" else "")
                    i = found[2]+1
                    continue
            if kind in ("class", "object") and (NAME.fullmatch(word) or word == "#") and (fresh or before in MODIFIER):
                k = i + (word == "#")
                name = self.at(k)
                k = self.generics(k+1)
                if self.at(k) == "(" and name not in BLOCKS and (kind == "class" or name != "catch"):
                    found = self.body(k)
                    if found and not found[2]:
                        self.keep(name, head, found[0], found[1], owner)
                        i = found[1]+1
                        continue
                if self.at(k) == ":" and kind == "class":
                    while k < end and self.at(k) not in ("=", ";", "}") and self.line[k] == self.line[i]:
                        k = self.match.get(k, k)+1
                if self.at(k) == ("=" if kind == "class" else ":"):
                    found = self.value(k+1, end)
                    if found:
                        self.keep(name, head, found[1], found[2], owner)
                        i = found[2]+1
                        continue
                    if kind == "object" and self.at(k+1) == "{" and k+1 in self.match:
                        self.block(k+2, self.match[k+1], "object", owner)
                        i = self.match[k+1]+1
                        continue
            if kind == "module" and word in ("const", "let", "var") and NAME.fullmatch(self.at(i+1)):
                name, k = self.at(i+1), i+2
                if self.at(k) == ":":
                    while k < end and self.at(k) not in ("=", ";"):
                        k = self.match.get(k, k)+1
                if self.at(k) == "=":
                    found = self.value(k+1, end)
                    if found:
                        self.keep(name, head if fresh or before in MODIFIER else i, found[1], found[2])
                        i = found[2]+1
                        continue
                    if self.at(k+1) == "{" and k+1 in self.match:
                        self.block(k+2, self.match[k+1], "object", name)
                        i = self.match[k+1]+1
                        continue
            if kind == "module" and word == "=" and NAME.fullmatch(before) and self.at(i-2) == ".":
                # app.use = function use() {}, exports.start = () => {}, Store.prototype.get = function () {}
                found = self.value(i+1, end)
                if found:
                    k = i-1
                    while self.at(k-1) == "." and NAME.fullmatch(self.at(k-2)):
                        k -= 2
                    chain = [self.at(x) for x in range(k, i, 2)]
                    owner_ = chain[-3] if len(chain) > 2 and chain[-2] == "prototype" else chain[-2] if len(chain) > 1 and chain[-2] not in ("exports", "module", "window", "globalThis", "this") else ""
                    self.keep(before, k, found[1], found[2], owner_)
                    i = found[2]+1
                    continue
            if kind == "module" and word == "(" and i in self.match and NAME.fullmatch(before) and before not in CONTROL:
                i = self.callback(i, before)
                continue
            if word == "{" and i in self.match:
                inside = "object" if kind == "object" or before in ("=", "(", ",", ":", "return", "default", "[", "=>") else "module"
                self.block(i+1, self.match[i], inside, "")
                i = self.match[i]+1
                continue
            if word in ("(", "[") and i in self.match:
                inside = self.function(i+1, self.match[i]) if kind == "module" and word == "(" and not NAME.fullmatch(before) else None
                if inside:
                    self.block(inside[1]+1, inside[2], "module", "")
                i = self.match[i]+1
                continue
            i += 1

    def callback(self, i, name):
        """it("stops at 80", () => {}) and router.get("/orders", handler) are functions that carry a name."""
        end, label = self.match[i], self.at(i+1)
        k = i-1
        while self.at(k-1) == "." and NAME.fullmatch(self.at(k-2)):
            k -= 2
        root = self.at(k)
        args, x = [i+1], i+1
        while x < end:
            if self.at(x) == ",":
                args.append(x+1)
            x = self.match.get(x, x)+1
        found = next((f for a in args if (f := self.function(a, end))), None)
        if found and root in GROUPS:
            self.block(found[1]+1, found[2], "module", "")
        elif found and label[:1] in ("'", '"', "`"):
            words = re.findall(r"[A-Za-z0-9]+", label)
            title = "_".join(words if root in TESTS else [name, *words])[:60].strip("_")
            self.keep(title if NAME.fullmatch(title) else "on_"+title, k, found[1], end)
        elif found:
            # $(function () { ... }) only wraps what it holds.
            self.block(found[1]+1, found[2], "module", "")
        else:
            for a in args:
                # createSlice({ reducers: { add() {} } }) and defineConfig({ transform() {} })
                if self.at(a) == "{" and a in self.match:
                    self.block(a+1, self.match[a], "object", "")
        return end+1

    def imported(self, i):
        k, names = i+1, []
        while k < self.size and self.at(k)[:1] not in ("'", '"', ";") and k < i+400:
            k += 1
        source = self.at(k)[1:-1] if self.at(k)[:1] in ("'", '"') else ""
        words = self.words[i+1:k]
        if words[:1] == ["type"]:
            words = words[1:]
        if "{" in words:
            a = words.index("{")
            for part in " ".join(words[a+1:words.index("}") if "}" in words else None]).split(","):
                pair = [w for w in part.split() if w != "type"]
                if pair:
                    names.append((pair[-1], pair[0]))
            words = words[:a]
        if words and NAME.fullmatch(words[0]) and words[0] != "from":
            names.append((words[0], "default"))
        if "*" in words and "as" in words:
            names.append((words[words.index("as")+1], "*"))
        for local, name in names:
            self.imports[local] = (source, name)
        return k+1


def definitions(text):
    """(first line, last line, name) for every function. One name per line."""
    try:
        found = File(text).found
    except (RecursionError, IndexError, KeyError):
        return []
    out = {}
    for f in found:
        out.setdefault((f["line"], f["name"]), (f["line"], max(f["line"], f["end"]), f["name"]))
    return sorted(out.values())


def shadows(file, f):
    """Parameters and local names of one function. They hide an import or a function with the same name."""
    w, (a, b) = file.words, f["body"]
    hidden = set(w[f["head"]:a])
    for i in range(a, b+1):
        if w[i] in ("const", "let", "var", "function", "class"):
            k = i+1
            hidden.update(w[k:file.match[k]] if k in file.match else w[k:k+1])
        elif w[i] == "(" and i in file.match and file.match[i]+1 < len(w) and w[file.match[i]+1] == "=>":
            hidden.update(w[i+1:file.match[i]])
        elif w[i] == "=>":
            hidden.add(w[i-1])
    return hidden - {f["name"]}


def outline(text):
    """What links need from one file. It is stored, so an unchanged file is not read again."""
    try:
        file = File(text)
    except (RecursionError, IndexError, KeyError):
        return None
    w, functions, classes = file.words, [], {}
    for f in file.found:
        a, b = f["body"]
        calls, hidden = set(), shadows(file, f)
        for i in range(a, b+1):
            word = w[i]
            if not NAME.fullmatch(word) or word in CONTROL:
                continue
            after = w[i+1] if i < len(w)-1 else ""
            before = w[i-1] if i else ""
            if word in hidden and before not in (".", "?."):
                continue
            if before == "<" and word[0].isupper() and (not NAME.fullmatch(w[i-2]) or w[i-2] in ("return", "default")):
                calls.add(("", word))
            elif after == "(" and before in (".", "?."):
                calls.add((w[i-2] if i > 1 and NAME.fullmatch(w[i-2]) and (i < 3 or w[i-3] not in (".", "?.")) else "?", word))
            elif after == "(":
                calls.add(("new" if before == "new" else "", word))
        functions.append([f["name"], f["line"], f["owner"], sorted(calls)])
        if f["owner"]:
            classes.setdefault(f["owner"], dict(methods={}))["methods"].setdefault(f["name"], [f["line"], 0])
    return dict(web=functions, imports=file.imports, classes=classes, bases=file.bases, numbers=constants(file))


def links(outlines, keys):
    """(caller, relation, called, basis, confidence) inside one repository."""
    top, methods, by_method = defaultdict(list), defaultdict(list), defaultdict(list)
    for origin, data in outlines.items():
        for name, line, owner, _ in data["web"]:
            key = keys.get((origin, line, name))
            if key:
                (methods[origin, owner, name] if owner else top[origin, name]).append(key)
                if owner:
                    by_method[name].append(key)
    only = lambda rows: rows[0] if rows and len(rows) == 1 else None

    def file(origin, source):
        if not source.startswith("."):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(origin), source))
        stem = re.sub(r"\.[cm]?[jt]sx?$", "", base)
        return next((p for p in (base, *(stem+e for e in WEB), *(f"{base}/index{e}" for e in WEB)) if p in outlines), None)
    for origin, data in outlines.items():
        for name, line, owner, calls in data["web"]:
            src = keys.get((origin, line, name))
            if not src:
                continue
            for via, word in calls:
                target, basis, sure = None, "source", 1
                if via in ("", "new"):
                    if word in data["imports"]:
                        place, real = data["imports"][word]
                        there = file(origin, place)
                        if there and via == "new":
                            target = only(methods.get((there, real, "constructor")))
                        elif there:
                            target = only(top.get((there, real)))
                            basis = "import"
                    else:
                        target = only(methods.get((origin, word, "constructor"))) if via == "new" else only(top.get((origin, word)))
                elif via == "this" and owner:
                    cls, seen = owner, set()
                    while cls and cls not in seen and not target:
                        seen.add(cls)
                        target = only(methods.get((origin, cls, word)))
                        cls = data["bases"].get(cls)
                elif via in data["imports"]:
                    place, real = data["imports"][via]
                    there = file(origin, place)
                    if there:
                        target = only(top.get((there, word))) if real == "*" else only(methods.get((there, real, word)))
                        basis = "import"
                elif (origin, via, word) in methods:
                    target = only(methods[origin, via, word])
                if not target and via not in ("", "new", "this") and word not in BUILTIN and len(word) > 3:
                    target, basis, sure = only(by_method.get(word)), "only method with this name", .5
                if target and target != src:
                    yield src, "possible_call", target, basis, sure


OPS = {"<", "<=", ">", ">=", "==", "===", "!=", "!=="}


def constants(file):
    """const LIMIT = 30 at the top of a file, as {name: [value, line]}."""
    w, out, depth = file.words, {}, 0
    for i, word in enumerate(w):
        depth += (word in OPEN) - (word in CLOSE)
        if not depth and word == "const" and i+4 <= len(w) and w[i+2:i+3] == ["="] and w[i+3].isdigit() and (i+4 == len(w) or w[i+4] in (";", ",") or file.line[i+4] > file.line[i+3]):
            out[w[i+1]] = [int(w[i+3]), file.line[i]]
    return out


def comparisons(body, first, numbers=()):
    """Names compared with one whole number in an if or a return, as {name: ([operator, value], line)}. Anything unclear is left out."""
    file = File(body)
    w, seen, clear = file.words, defaultdict(int), {}
    for i, word in enumerate(w):
        if word in OPS and i and i+1 < len(w):
            for side in (w[i-1], w[i+1]):
                if NAME.fullmatch(side):
                    seen[side] += 1
    local = {w[i+1] for i in range(len(w)-1) if w[i] in ("const", "let", "var")} | {w[i-1] for i in range(1, len(w)) if w[i] == "="}
    for i, word in enumerate(w):
        if word == "if" and i+1 in file.match:
            a, b = i+2, file.match[i+1]
        elif word == "return":
            a = b = i+1
            while b < len(w) and w[b] not in (";", "}") and file.line[b] == file.line[i]:
                b = file.match.get(b, b)+1
        elif word == "=>" and i+1 < len(w) and w[i+1] != "{":
            a, b = i+1, len(w)
            while b > a and w[b-1] in (";", ")", "}"):
                b -= 1
        else:
            continue
        part = w[a:b]
        if {"|", "!", "?", "??"} & set(part):
            continue
        k = a
        while k < b:
            end = k
            while end < b and w[end] != "&":
                end += 1
            term, at = w[k:end], k
            if term[:2] == ["this", "."]:
                term, at = term[2:], k+2
            if len(term) == 3 and NAME.fullmatch(term[0]) and term[1] in OPS and seen[term[0]] == 1:
                op = {"===": "==", "!==": "!="}.get(term[1], term[1])
                if term[2].isdigit():
                    clear[term[0]] = ([op, int(term[2])], first+file.line[at]-1)
                elif term[2] in numbers and term[2] not in local:
                    clear[term[0]] = ([op, numbers[term[2]][0]], numbers[term[2]][1])
            k = end+1
            while k < b and w[k] == "&":
                k += 1
    return clear
