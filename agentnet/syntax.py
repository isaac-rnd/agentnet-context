"""Optional Tree-sitter front end. Persist only bounded names, paths and call sites."""
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import PurePosixPath
import posixpath
import re

EXTENSIONS = (".java", ".js", ".ts", ".tsx", ".go")
FUNCTIONS = {"function_declaration", "method_declaration", "method_definition",
             "arrow_function", "function_expression", "generator_function_declaration"}


@lru_cache(maxsize=1)
def languages():
    from tree_sitter import Language
    import tree_sitter_go as go
    import tree_sitter_java as java
    import tree_sitter_javascript as js
    import tree_sitter_typescript as ts
    return {ext: Language(factory()) for ext, factory in {
        ".go": go.language, ".java": java.language, ".js": js.language,
        ".ts": ts.language_typescript, ".tsx": ts.language_tsx}.items()}


def text(node):
    return node.text.decode("utf8") if node else ""


def field(node, name):
    return node.child_by_field_name(name)


def walk(root, prune=()):
    stack = [root]
    while stack:
        item = stack.pop()
        yield item
        if item.type not in prune:
            stack.extend(reversed(item.named_children))


def calls(fn):
    body = field(fn, "body")
    if not body:
        return []
    params = field(fn, "parameters") or field(fn, "parameter")
    shadow = {text(n) for n in walk(params) if n.type == "identifier"} if params else set()
    found = set()
    for n in walk(body, FUNCTIONS):
        if n.type in ("variable_declarator", "function_declaration"):
            shadow.add(text(field(n, "name")))
        if n.type == "short_var_declaration":
            shadow.update(text(a) for a in field(n, "left").named_children)
        if n.type == "method_invocation":
            receiver, name = text(field(n, "object")), text(field(n, "name"))
        elif n.type == "call_expression":
            target = field(n, "function")
            if target.type == "identifier":
                receiver, name = "", text(target)
            elif target.type == "member_expression":
                receiver, name = text(field(target, "object")), text(field(target, "property"))
            else:
                continue
        else:
            continue
        if name and (not receiver or re.fullmatch(r"[\w$]+", receiver)):
            found.add((receiver, name))
    return sorted(pair for pair in found if (pair[0] or pair[1]) not in shadow)[:256]


def extract(origin, source):
    from tree_sitter import Parser
    path = PurePosixPath(origin)
    root = Parser(languages()[path.suffix]).parse(source.encode("utf8")).root_node
    meta = dict(package="", imports=[], functions=[], invalid=root.has_error)
    if root.has_error:
        return [("file", path.name, 1, source)], meta
    parts, spans = [], []
    for n in walk(root, FUNCTIONS):
        if n.type in ("package_clause", "package_declaration"):
            meta["package"] = text(n.named_children[-1])
        elif n.type == "import_statement":
            module = text(field(n, "source"))[1:-1]
            if module.startswith(("./", "../")) and not text(n).startswith("import type "):
                for s in walk(n):
                    if s.type == "import_specifier" and not text(s).startswith("type "):
                        name = text(field(s, "name"))
                        meta["imports"].append([text(field(s, "alias")) or name, module, name])
                    elif s.type == "namespace_import":
                        meta["imports"].append([text(s.named_children[-1]), module, "*"])
                    elif s.type == "identifier" and s.parent.type == "import_clause":
                        meta["imports"].append([text(s), module, "default"])
        elif n.type == "import_declaration" and path.suffix == ".java":
            if any(ch.type == "asterisk" for ch in n.children):
                continue
            full = text(n.named_children[-1])
            static = any(ch.type == "static" for ch in n.children)
            module, _, method = full.rpartition(".") if static else (full, "", "*")
            meta["imports"].append([full.split(".")[-1], module, method])
        elif n.type in FUNCTIONS:
            top = n
            if n.type in ("arrow_function", "function_expression"):
                if n.parent.type != "variable_declarator":
                    continue
                name = text(field(n.parent, "name"))
                top = n.parent.parent
            else:
                name = text(field(n, "name"))
            if not re.fullmatch(r"[\w$]+", name) or not field(n, "body"):
                continue
            owner = ""
            if n.type in ("method_declaration", "method_definition"):
                if path.suffix == ".go":
                    continue
                owner = text(field(n.parent.parent, "name"))
            exported = top.parent is not None and top.parent.type == "export_statement"
            if exported:
                top = top.parent
            line = top.start_point.row + 1
            meta["functions"].append(dict(name=name, owner=owner, line=line,
                public=exported, default=exported and any(c.type=="default" for c in top.children),
                static=any(c.type=="static" for ch in n.children if ch.type=="modifiers" for c in ch.children),
                calls=calls(n)))
            spans.append((line, top.end_point.row+1, name, text(top)))
    counts = Counter((line, name) for line, _, name, _ in spans)
    used = set()
    for line, end, name, body in spans:
        if counts[line, name] == 1:
            kind = "test" if "test" in origin.lower() or name.lower().startswith("test") else "symbol"
            parts.append((kind, name, line, body))
            used.update(range(line, end+1))
    rest = [(i, s) for i,s in enumerate(source.splitlines(), 1) if i not in used and s.strip()]
    if rest:
        parts.append(("file", path.name, rest[0][0], "\n".join(s for _,s in rest)))
    return parts, meta


def resolve(units, keys):
    """Resolve only unique, repository-scoped candidates from parsed call sites."""
    targets = defaultdict(list)
    for origin, unit in units.items():
        repo = origin.partition("/")[0]
        for fn in unit["functions"]:
            key = keys.get((origin, fn["line"], fn["name"]))
            if not key:
                continue
            name, owner = fn["name"], fn["owner"]
            targets[origin, owner, name].append(key)
            if origin.endswith(".java") and fn["static"]:
                cls = ".".join(filter(None, [unit["package"], owner]))
                targets[repo, cls, name].append(key)
            if origin.endswith(".go"):
                targets[posixpath.dirname(origin), unit["package"], name].append(key)
            if fn["public"]:
                targets[origin, "@export", "default" if fn["default"] else name].append(key)
    for origin, unit in units.items():
        aliases = defaultdict(list)
        for alias, module, member in unit["imports"]:
            aliases[alias].append((module, member))
        repo = origin.partition("/")[0]
        for fn in unit["functions"]:
            src = keys.get((origin, fn["line"], fn["name"]))
            if not src:
                continue
            for obj, name in fn["calls"]:
                ref = obj or name
                if ref in aliases:
                    if len(aliases[ref]) != 1:
                        continue
                    module, member = aliases[ref][0]
                    if bool(obj) != (member == "*"):
                        continue
                    if origin.endswith(".java"):
                        key = (repo, module, name if obj else member)
                    else:
                        base = posixpath.normpath(posixpath.join(posixpath.dirname(origin), module))
                        if base.partition("/")[0] != repo:
                            continue
                        choices = [base] if base in units else [
                            base.removesuffix(".js")+suffix for suffix in
                            (".ts", ".tsx", ".js", "/index.ts", "/index.tsx", "/index.js")]
                        files = [p for p in choices if p in units]
                        if len(files) != 1:
                            continue
                        key = (files[0], "@export", name if obj else member)
                elif origin.endswith(".go") and not obj:
                    key = (posixpath.dirname(origin), unit["package"], name)
                elif origin.endswith(".java") and obj and obj != "this":
                    key = (repo, ".".join(filter(None, [unit["package"], obj])), name)
                elif obj == "this" or origin.endswith(".java") and not obj:
                    key = (origin, fn["owner"], name)
                elif not obj:
                    key = (origin, "", name)
                else:
                    continue
                choices = targets.get(key, [])
                if len(choices) == 1 and choices[0] != src:
                    yield src, "possible_call", choices[0]
