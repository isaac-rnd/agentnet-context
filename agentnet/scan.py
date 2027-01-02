"""Extract evidence from tracked code and explicitly listed text records."""
import ast
import os
from pathlib import Path
import re
import subprocess
import stat

from .documents import CONVERTED, MAX_BYTES
from .features import digest
from .jvm_ts import EXT, definitions
from .inference import primary, python_edges, event_edges

EXTENSIONS = {".py", ".java", ".md", ".ts", ".tsx", ".js", ".go", ".rs",
              ".yaml", ".yml", ".toml", ".properties", ".sql"}
SKIP = {".git", ".venv", ".agentnet", ".private", "node_modules", "dist",
        "__pycache__", "vendor", "build", "target", "secrets", ".github"}
# Raise this when the same file would be split or linked differently, so that existing indexes are rebuilt.
REVISION = 2
SENSITIVE_PATTERN = re.compile(r"(?im)(-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:api[_-]?key|password|token|secret)\s*[:=]\s*['\"]?[^\s]{8,}|gh[pousr]_[A-Za-z0-9]{25,})")


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
        stderr=subprocess.DEVNULL, timeout=20)


def inventory(cfg):
    head, files, stamp = scan_root(cfg)
    if not cfg.get("repositories"):
        return head, files, stamp
    heads = {"main": head}
    stamps = {"main": stamp}
    for alias, directory in sorted(cfg["repositories"].items()):
        child = dict(cfg, _root=str((Path(cfg["_base"]) / directory).resolve()))
        heads[alias], extra, stamps[alias] = scan_root(child)
        for key, path in extra.items():
            if key.startswith("repo/"):
                files[f"repo@{alias}/" + key[5:]] = path
    return heads, files, digest(stamps)


def scan_root(cfg):
    root = Path(cfg["_root"])
    if not root.is_dir():
        raise ValueError("Missing project folder")
    repo = (root / ".git").exists()
    if repo:
        head = git(root, "rev-parse", "HEAD").decode().strip()
        paths = [Path(os.fsdecode(x)) for x in git(root, "ls-files", "-z").split(b"\0") if x]
    else:
        if not cfg.get("allow_folder"):
            raise ValueError("Select a Git root with a commit or explicitly enable allow_folder")
        head = "folder"
        paths = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
            paths.extend((Path(folder)/f).relative_to(root) for f in files)
    records = {}
    for item in cfg.get("sources", []):
        if "path" in item:
            path = Path(cfg["_base"]) / item["path"]
            if path.is_symlink() or not path.is_file():
                raise ValueError("Missing or symlinked local record")
            if path.resolve() in records:
                raise ValueError("One record per source path")
            records[path.resolve()] = item["id"]
    files, stamps, parents = {}, {}, {root: True}
    for rel in sorted(paths):
        path = root / rel
        if (rel.suffix.lower() not in EXTENSIONS or rel.is_absolute() or
                any(x in SKIP or x.startswith(".") for x in rel.parts)
                or re.search(r"(?i)(credential|private[-_]?key|secret|password|\.min\.js)", path.name)
                or path in records):
            continue
        # Resolve each directory once, rejecting symlink ancestors as well as leaves.
        parent = path.parent
        if parent not in parents:
            parents[parent] = parent.resolve() == parent and parent.is_relative_to(root)
        if not parents[parent]:
            continue
        try:
            st = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_size > 256_000:
            continue
        key = "repo/"+rel.as_posix()
        files[key] = path
        stamps[key] = [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]
    for path, name in records.items():
        st = path.stat()
        if st.st_size > (MAX_BYTES if path.suffix.lower() in CONVERTED else 120_000):
            raise ValueError("Oversize record")
        key = "src/"+name
        files[key] = path
        stamps[key] = [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]
    return head, files, digest([cfg, head, stamps])


def split_text(text, limit=1800):
    while text:
        n = len(text) if len(text) <= limit else text.rfind("\n", 0, limit)
        if n < 1:
            n = limit
        yield text[:n]
        text = text[n:].lstrip("\n")


def parse(path, text):
    """Yield kind, symbol, first line and chunk. No project code is executed."""
    lines = text.splitlines()
    found = []
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            tree = None
        if tree:
            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found.append((fn.lineno, fn.end_lineno, fn.name))
    elif path.endswith(EXT):
        found = definitions(path, text)
    elif path.endswith((".js", ".rs", ".go")):
        pat = (r"^\s*(?:(?:public|private|protected|static|final|async|export|override|abstract)\s+)*"
               r"(?:[\w<>\[\].,?]+\s+)([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*(?::[^=]+)?\s*(?:throws [^{]+)?\{")
        for n, line in enumerate(lines, 1):
            m = re.match(pat, line)
            if m:
                depth, end = 0, n
                for end in range(n, len(lines)+1):
                    depth += lines[end-1].count("{") - lines[end-1].count("}")
                    if depth <= 0:
                        break
                found.append((n, end, m[1]))
    parts = Path(path.lower()).parts
    testing = (bool({"tests", "test", "__tests__"}.intersection(parts[:-1]))
               or bool(re.search(r"(^test[_.-]|[_.-](test|spec)[_.-]|test(s)?\.java$)", parts[-1])))
    taken = set()
    for start, end, name in sorted(set(found)):
        kind = "test" if testing or name.startswith("test_") or bool(re.match(r"test[A-Z]",name)) else "symbol"
        yield kind, name, start, "\n".join(lines[start-1:end])
        taken.update(range(start, end+1))
    residual = [(n, s) for n, s in enumerate(lines, 1) if n not in taken and s.strip()]
    if residual:
        kind = "doc" if path.endswith(".md") else "file"
        yield kind, Path(path).name, residual[0][0], "\n".join(s for n, s in residual)


def edges(nodes, parsed=()):
    by_symbol, by_record, links, by_file = {}, {}, set(), {}
    groups = {}
    for key, kind, name, body, origin in nodes:
        if origin.startswith(("repo/", "repo@")):
            alias, _, path = origin.partition("/")
            groups.setdefault(alias, []).append((key, kind, name, body, "repo/" + path))
    for group in groups.values():
        links.update(python_edges(group))
    if len(groups) > 1:
        links.update(event_edges([row for group in groups.values() for row in group]))
    for key, kind, name, body, origin in nodes:
        if origin.startswith("repo/") and key == primary(key):
            by_file.setdefault(origin, []).append(key)
        if kind == "symbol" and not key.endswith("~part"):
            by_symbol.setdefault(name, set()).add(key)
        if origin.startswith("src/"):
            by_record[name] = origin
    ref_pattern = re.compile(r"(?<![\w-])(?:[A-Za-z0-9_]+-)*[A-Za-z0-9_]+(?![\w-])")
    for key, kind, name, body, origin in nodes:
        base = primary(key)
        if key != base:
            links.add((key, "part_of", base))
        if origin.startswith("git/"):
            # Only the subject carries references. Filenames are not mentions.
            lines = body.splitlines()
            body = lines.pop(0) if key == base and lines else ""
            for changed in lines:
                for target in by_file.get(changed, [])[:24]:
                    links.add((key, "changed_file_containing", target))
        for ref in set(ref_pattern.findall(body)):
            if ref in by_record and by_record[ref] != origin:
                links.add((key,"mentions",by_record[ref]))
        if origin in parsed or (origin.startswith(("repo/", "repo@")) and origin.endswith((".py", *EXT))):
            continue
        for sym in set(re.findall(r"[A-Za-z_$][\w$]*",body)) & by_symbol.keys():
            if sym == name or len(by_symbol[sym]) != 1:
                continue
            target = next(iter(by_symbol[sym]))
            if origin.startswith(("repo/", "repo@")) and origin.partition("/")[0] != target.partition("/")[0]:
                continue
            if re.search(r"\b"+re.escape(sym)+r"\s*\(",body) and kind in ("symbol","test"):
                rel = "possible_call"
            else:
                rel = "names"
            links.add((key,rel,target))
    return sorted(links)


def history(cfg, available):
    """Index ticket subjects and optional modal rule hints touching scoped files."""
    from .discovery import statements
    discover=cfg.get("discover_history") is True
    tickets = {s["id"] for s in cfg.get("sources", []) if s["kind"] == "ticket"}
    depth = cfg.get("history", 50)
    if type(depth) is not int or not 0 <= depth <= 500:
        raise ValueError("history must be between 0 and 500")
    if (not tickets and not discover) or not depth:
        return {}
    raw = git(cfg["_root"], "log", "--no-renames", "--no-ext-diff", "--no-textconv",
              f"-{depth}", "--format=%x1e%H%x00%s", "--name-only", "-z")
    changes = {}
    for record in raw.split(b"\x1e")[1:]:
        fields = record.decode("utf-8", errors="replace").split("\x00")
        if len(fields) < 2 or not re.fullmatch("[0-9a-f]{40,64}",fields[0]):
            continue
        sha, subject = fields[:2]
        matched=tickets.intersection(re.findall(r"[\w]+(?:-[\w]+)*",subject))
        if (not matched and not (discover and any(statements(subject)))) or SENSITIVE_PATTERN.search(subject):
            continue
        paths = ["repo/"+f.lstrip("\n") for f in fields[2:]]
        paths = [p for p in paths if p in available and "\n" not in p][:30]
        if paths:
            text = "\n".join([subject[:350],*paths])
            changes["git/"+sha] = (text, digest(text.encode()))
    return changes
