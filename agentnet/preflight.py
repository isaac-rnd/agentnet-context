"""Read Git objects for reviewed decision functions. Never import project code."""
from collections import Counter
from contextlib import closing
from datetime import date
from importlib.resources import files
from pathlib import Path
import re

from .behavior import check, classify, reviewed
from .dashboard import private_write
from .engine import fit, resolve
from .expressions import decision, identifier
from .features import canonical, digest
from .scan import git
from .store import config, connect, require_fresh

FAIL = ("unexpected_change", "missed_change", "existing_violation")
LIMIT = "Static results cover reviewed inputs only. Run independent tests before merging."


def parts(target):
    path, sep, name = target.partition("#")
    stem, _, suffix = path.rpartition(".")
    if (not sep or suffix not in ("py","java","ts") or len(target) > 250 or path == "__future__.py"
            or not all(map(identifier, [*stem.split("/"), name]))):
        raise ValueError("Use a Python, Java or TypeScript path relative to the Git root and #function")
    return path, name


def interpret(raw, name, path):
    if path.endswith(".py"):
        return decision(raw, name)
    from .typed import typed
    return typed(raw, name, path)


def main_head(st):
    head = st["head"]
    head = head["main"] if isinstance(head, dict) else head
    if not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", head):
        raise ValueError("Preflight requires a Git root with a commit")
    return head


def blob(root, oid):
    if (not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", oid)
            or int(git(root, "--no-replace-objects", "cat-file", "-s", oid)) > 8192):
        raise ValueError("Expected a small regular Git blob")
    return git(root, "--no-replace-objects", "cat-file", "blob", oid)


def same_file(cfg, st, path, raw):
    key = "repo/" + path
    if key not in st["versions"]:
        return False
    current = (Path(cfg["_root"]) / path).read_bytes()
    return (digest(current) == st["versions"][key]
            and raw.replace(b"\r\n", b"\n") == current.replace(b"\r\n", b"\n"))


def bind(cfg, st, table, target):
    path, name = parts(target)
    root = cfg["_root"]
    head = main_head(st)
    entry = git(root, "--no-replace-objects", "ls-tree", "-z", head, "--", path)
    if not entry.startswith((b"100644 blob ", b"100755 blob ")) or "repo/"+path not in st["versions"]:
        raise ValueError("Review an regular indexed decision file in HEAD")
    oid = entry.split(b"\t")[0].split()[2].decode()
    raw = blob(root, oid)
    if not same_file(cfg, st, path, raw) or git(root, "diff-index", "--cached", head, "--", path):
        raise ValueError("Review the clean target before editing")
    _, run = interpret(raw, name, path)
    for row in table["cases"]:
        if canonical(run(row["input"])) != canonical(row["before"]):
            raise ValueError("HEAD disagrees with reviewed baseline at "+row["id"])
    table.update(target=target, base_blob=oid)


def staged(root, head):
    return git(root, "--no-replace-objects", "diff-index", "--cached", "--raw", "-z",
               "--no-abbrev", "--no-renames", "--no-ext-diff", head, "--")


def changes(raw):
    fields = raw.split(b"\0")[:-1]
    if len(fields) % 2:
        raise ValueError("Unexpected Git index")
    for meta, path in zip(fields[::2], fields[1::2]):
        old, new, base, patch, kind = meta[1:].decode().split()
        supported = kind == "M" and old == new and old in ("100644","100755")
        yield path.decode("utf8", errors="replace"), base, patch, supported


def contrast(first, rows):
    # Find a single input whose value distinguishes a passing case with a
    # different expected decision. This is evidence in the finite grid only.
    for other in rows:
        if (other["outcome"] not in ("preserved", "intended_change")
                or canonical(other["expected"]) == canonical(first["expected"])):
            continue
        keys = [k for k,v in first["input"].items() if canonical(v) != canonical(other["input"][k])]
        if len(keys) == 1:
            return dict(field=keys[0], case=other)


def assertion(name, case):
    args = ", ".join(f"{key}={value!r}" for key,value in sorted(case["input"].items()))
    # Compare both type and value so 1 and True stay distinct.
    expected = case["expected"]
    return (f"    actual = {name}({args})\n"
            f"    assert type(actual) is type({expected!r}) and actual == {expected!r}")


def inspect_table(db, cfg, st, entry, base, patch, supported, day):
    ticket, scope = entry["ticket"], entry["scope"]
    check(db, cfg, st, ticket, scope, day)
    table = reviewed(cfg, st, ticket, scope, day)
    path, name = parts(table["target"])
    out = dict(ticket=ticket, scope=scope, target=table["target"], review=table["review"],
               rules=resolve(db,cfg,st,ticket,scope,day)[0], status="unknown")
    if not supported or table["base_blob"] != base:
        return dict(out, reason="Target type or baseline changed. Review again.")
    if "repo/"+path not in st["versions"]:
        return dict(out, reason="Target unavailable in the index.")
    try:
        raw = blob(cfg["_root"], patch)
    except ValueError:
        return dict(out, reason="Target exceeds the decision size limit.")
    if not same_file(cfg, st, path, raw):
        return dict(out, reason="Staged and indexed bytes differ. Reconcile the edits and sync.")
    try:
        params, before = interpret(blob(cfg["_root"], base), name, path)
        signature, after = interpret(raw, name, path)
        if params != signature:
            return dict(out, reason="Function signature changed.")
        rows = []
        for case in table["cases"]:
            left, right = before(case["input"]), after(case["input"])
            rows.append(dict(case, candidate=right, outcome=classify(case,left,right)))
    except (TypeError, ValueError):
        return dict(out, reason="Unsupported decision or input. Use an independent runner.")
    counts = Counter(row["outcome"] for row in rows)
    failed = [row for row in rows if row["outcome"] in FAIL]
    status = "fail" if failed else "unknown" if counts["unknown"] else "pass"
    out.update(status=status, counts=dict(counts), cases=rows, base_blob=base, staged_blob=patch)
    if failed:
        first = failed[0]
        pair = contrast(first, rows)
        out.update(first=first)
        if pair:
            out["contrast"] = pair
        examples = [first, pair["case"]] if pair else [first]
        if path.endswith(".py"):
            out["regression"] = "\n".join(assertion(name,row) for row in examples)
        else:
            prefix = Path(path).stem+"." if path.endswith(".java") else ""
            calls = []
            for row in examples:
                args = ", ".join(canonical(row["input"][k]) for k,_ in params)
                calls.append(f"{prefix}{name}({args})  // expected {canonical(row['expected'])}")
            out["regression"] = "\n".join(calls)
    return out


def analyze(path):
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(path)
        st = require_fresh(db,cfg)
        day = date.today()
        head = main_head(st)
        raw = staged(cfg["_root"], head)
        by_file = {}
        for table in cfg.get("tables", []):
            if "target" in table:
                by_file.setdefault(parts(table["target"])[0], []).append(table)
        reports, unbound = [], 0
        for filename, base, patch, supported in changes(raw):
            tables = by_file.get(filename)
            if not tables:
                unbound += 1
                continue
            for table in tables:
                if len(reports) >= 32:
                    raise ValueError("Review at most 32 tables per staged patch")
                reports.append(inspect_table(db,cfg,st,table,base,patch,supported,day))
        states = {r["status"] for r in reports}
        status = ("fail" if "fail" in states else
                  "unknown" if unbound or not states or "unknown" in states else "pass")
        result = dict(status=status, snapshot=st["snapshot"], head=head, patch=digest(raw),
                      unbound_files=unbound, reports=reports, warning=LIMIT)
        if not raw:
            result["reason"] = "No staged changes."
        elif unbound:
            result["reason"] = "Some staged files have no reviewed target."
        if raw != staged(cfg["_root"],head) or day != date.today():
            raise ValueError("Staged changes or review date changed. Retry.")
        require_fresh(db,config(path))
        return cfg, result


def compact(cfg, result, budget):
    if not 128 <= budget <= 16000:
        raise ValueError("Invalid budget")
    reports = [{k:v for k,v in r.items() if k!="cases"} for r in result["reports"]]
    return fit(cfg, dict(result,reports=reports), None, budget)


def tests(result):
    snippets = []
    for i, report in enumerate(result["reports"]):
        if "regression" in report:
            path, name = parts(report["target"])
            if not path.endswith(".py"):
                raise ValueError("Use --vectors for Java, TypeScript or mixed patches")
            module = path[:-3].replace("/",".")
            body = assertion("decide", report["first"])
            if "contrast" in report:
                body += "\n" + assertion("decide", report["contrast"]["case"])
            snippets.append(f"def test_agentnet_{i}():\n    from {module} import {name} as decide\n"+body)
    if not snippets:
        raise ValueError("No failing cases to export")
    return "\n\n".join(snippets)+"\n"


def render(result, fixed=None):
    data = canonical([result, fixed] if fixed else [result])
    safe = data.replace("&",r"\u0026").replace("<",r"\u003c").replace(">",r"\u003e")
    return files("agentnet").joinpath("preflight.html").read_text(encoding="utf8").replace("@DATA@",safe)


def preflight(path, budget=4000, html=None, test_file=None, vectors=None):
    cfg, result = analyze(path)
    reply = compact(cfg,result,budget)
    roots = [Path(cfg["_root"]), *(Path(cfg["_base"])/p for p in cfg.get("repositories",{}).values())]
    if vectors and test_file and any(not parts(r["target"])[0].endswith(".py") for r in result["reports"]):
        raise ValueError("Use --vectors alone for typed patches")
    for dest,suffix in ((html,".html"),(test_file,".py"),(vectors,".json")):
        if dest and (dest.suffix != suffix or dest.exists()
                     or any(dest.resolve().is_relative_to(root.resolve()) for root in roots)):
            raise ValueError("Choose new private output files outside all checkouts")
    if vectors:
        rows = [dict(target=r["target"],review=r["review"],ticket=r["ticket"],scope=r["scope"],
                     cases=[dict(id=x["id"],input=x["input"],expected=x["expected"]) for x in r["cases"]])
                for r in result["reports"] if r.get("cases")]
        if (not rows or result["unbound_files"] or len(rows)!=len(result["reports"])
                or any(r["counts"].get("unknown") for r in result["reports"])):
            raise ValueError("Resolve unverified targets before exporting test vectors")
    if test_file:
        private_write(test_file, tests(result))
    if vectors:
        private_write(vectors,canonical(dict(patch=result["patch"],targets=rows))+"\n")
    if html:
        private_write(html, render(result))
    return reply
