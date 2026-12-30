"""Small, static Python reference resolver. Never import or execute project code."""
import ast
from collections import ChainMap, defaultdict
from pathlib import PurePosixPath
import re
from textwrap import dedent
import tomllib


def primary(key):
    """Return the first node ID for a segmented evidence unit."""
    return re.sub(r"/[0-9]+~part$", "", key)


def module_name(origin):
    path = PurePosixPath(origin[5:]).with_suffix("")
    return ".".join((path.parent if path.name == "__init__" else path).parts)


def config_keys(origin, body):
    # Match top-level declarations only, never values, comments or arbitrary words.
    if origin.endswith(".toml"):
        try:
            fields = tomllib.loads(body)
        except (ValueError, RecursionError):
            return ()
        return [name for name, value in fields.items() if not isinstance(value, dict)]
    if origin.endswith((".yaml", ".yml")):
        return re.findall(r"^([A-Z][A-Z0-9_]*):(?=\s|$)", body, re.M)
    if origin.endswith(".properties"):
        return re.findall(r"^([A-Z][A-Z0-9_]*)[ \t]*[:=]", body, re.M)
    return ()


def bindings(statements, origin):
    """Map simple imports to qualified names. A shadowed name resolves to None."""
    names = {}
    package = origin[5:].split("/")[:-1]
    for stmt in statements:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            prefix = ""
            if isinstance(stmt, ast.ImportFrom):
                parts = []
                if stmt.level:
                    if stmt.level > len(package):
                        return None
                    parts = package[:len(package) - stmt.level + 1]
                if stmt.module:
                    parts.append(stmt.module)
                if parts:
                    prefix = ".".join(parts) + "."
            for item in stmt.names:
                if item.name == "*":
                    return None
                local = item.asname or item.name.split(".")[0]
                target = prefix + (item.name if item.asname else local)
                names[local] = target if local not in names else None
            continue
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                names[node.id] = None
            elif isinstance(node, ast.arg):
                names[node.arg] = None
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names[node.name] = None
            elif isinstance(node, ast.ExceptHandler) and node.name:
                names[node.name] = None
            elif isinstance(node, ast.alias):  # conditional import
                names[node.asname or node.name.split(".")[0]] = None
    return names


def qualified(expr, names):
    attrs = []
    while isinstance(expr, ast.Attribute):
        attrs.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name) and names.get(expr.id):
        return ".".join([names[expr.id], *reversed(attrs)])
    return None


def references(tree, names):
    """Inspect one scope. Nested definitions have their own evidence nodes."""
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))
        if isinstance(node, ast.Call):
            target = qualified(node.func, names)
            if target:
                yield "possible_call", target
            if target not in ("os.getenv", "os.environ.get") or not node.args:
                continue
            field = node.args[0]
        elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)
              and qualified(node.value, names) == "os.environ"):
            field = node.slice
        else:
            continue
        if isinstance(field, ast.Constant) and isinstance(field.value, str):
            yield "reads_config_key", field.value


def units(nodes):
    """Rejoin evidence chunks in numeric order, independent of SQLite row order."""
    chunks = defaultdict(dict)
    for key, _, _, body, origin in nodes:
        if origin.startswith("repo/") and origin.endswith((".py", ".toml", ".properties", ".yaml", ".yml")):
            base = primary(key)
            index = 0 if key == base else int(key[len(base)+1:].removesuffix("~part"))
            chunks[base][index] = body
    for key, kind, name, _, origin in nodes:
        if key in chunks:
            parts = chunks[key]
            yield key, kind, name, "\n".join(parts[i] for i in sorted(parts)), origin


def python_edges(nodes):
    """Resolve direct calls to top-level functions in a file or explicit module."""
    bodies = []
    file_names = {}
    functions = defaultdict(lambda: defaultdict(set))
    modules = defaultdict(set)
    settings = defaultdict(set)
    for key, kind, name, body, origin in units(nodes):
        if not origin.endswith(".py"):
            for field in config_keys(origin, body):
                if re.fullmatch(r"[A-Z][A-Z0-9_]{3,}", field):
                    settings[field].add(key)
            continue
        module = module_name(origin)
        modules[module].add(origin)
        if module.startswith("src."):
            modules[module[4:]].add(origin)
        # Indented defs are methods or nested functions, not module exports.
        if kind == "symbol" and body.startswith(("def ", "async def ")):
            functions[origin][name].add(key)
        if kind == "file":
            # A partial class in the residual text may prevent import resolution.
            try:
                file_names[origin] = bindings(ast.parse(body).body, origin)
            except (SyntaxError, ValueError, RecursionError):
                file_names[origin] = None
        elif kind in ("symbol", "test"):
            bodies.append((key, origin, body))

    for origin, exports in functions.items():
        names = file_names.setdefault(origin, {})
        if names is not None:
            for name in exports:
                names[name] = None if name in names else name

    for key, origin, body in bodies:
        try:
            tree = ast.parse(dedent(body))
        except (SyntaxError, ValueError, RecursionError):
            continue
        if len(tree.body) != 1 or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        fn = tree.body[0]
        imports = file_names.get(origin, {})
        local = bindings([fn.args, *fn.body], origin)
        if imports is None or local is None:
            continue
        for relation, ref in references(fn, ChainMap(local, imports)):
            if relation == "reads_config_key":
                targets = settings.get(ref, ())
            else:
                module, _, name = ref.rpartition(".")
                files = modules.get(module, ()) if module else (origin,)
                if len(files) != 1:
                    continue
                destination = next(iter(files))
                exports = file_names.get(destination)
                if not exports or exports.get(name) != name:
                    continue
                targets = functions[destination].get(name, ())
            if len(targets) == 1 and key not in targets:
                yield key, relation, next(iter(targets))


def event_edges(nodes):
    """Match literal qualified topics across Python repositories only."""
    topics = defaultdict(lambda: (set(), set()))
    for key, kind, _, body, origin in units(nodes):
        if kind != "symbol" or not origin.endswith(".py"):
            continue
        try:
            fn = ast.parse(dedent(body)).body[0]
        except (IndexError, SyntaxError, ValueError, RecursionError):
            continue
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        stack = list(fn.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            stack.extend(ast.iter_child_nodes(node))
            if not isinstance(node, ast.Call) or not node.args:
                continue
            method = getattr(node.func, "attr", getattr(node.func, "id", ""))
            topic = node.args[0]
            if (method in ("publish", "subscribe") and isinstance(topic, ast.Constant)
                    and isinstance(topic.value, str)
                    and re.fullmatch(r"[\w-]+(?:[./:][\w-]+)+", topic.value)
                    and len(topic.value) <= 160):
                topics[topic.value][method == "subscribe"].add(key)
    for topic, (senders, readers) in topics.items():
        if len(senders) * len(readers) > 256:
            continue
        for sender in senders:
            for reader in readers:
                if sender.partition("/")[0] != reader.partition("/")[0]:
                    yield sender, "possible_event:" + topic, reader
