"""Reviewable team decisions and explicit, evidence-backed drift checks."""
import ast
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
from textwrap import dedent

from . import web
from .connectors import remote
from .behavior import binding, check, diff, reviewed, read_json
from .engine import fit, node, resolve
from .features import canonical
from .scan import SENSITIVE_PATTERN
from .store import config, connect, governing, require_fresh

# Files whose comparisons with a number can be read.
CHECKED = (".py", *web.WEB)


def record(path,ticket,scope,field,until,text,output):
    from .dashboard import private_write
    today = date.today()
    path,output = Path(path),Path(output)
    if output.parent.resolve()!=path.parent.resolve() or output.suffix!=".json":
        raise ValueError("Choose a new JSON manifest beside the original")
    if len(text)>600 or not text.strip() or SENSITIVE_PATTERN.search(text) or "\0" in text:
        raise ValueError("Write a short, non-sensitive decision rationale")
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        raw = path.read_bytes()
        cfg = config(path)
        if "access_file" in cfg or remote(cfg):
            raise ValueError("Record decisions in a private local manifest only")
        st = require_fresh(db,cfg)
        check(db,cfg,st,ticket,scope,today)
        rules,_ = resolve(db,cfg,st,ticket,scope,today)
        if field not in rules or not today<date.fromisoformat(until)<=date.fromisoformat(rules[field]["until"]):
            raise ValueError("Choose an active field and a future expiry within its approval window")
        rule = rules[field]
        note = dict(ticket=ticket,scope=scope,field=field,owner=rule["owner"],source=rule["id"],
                    revision=reviewed_revision(db,st,rule),created=today.isoformat(),until=until,
                    binding=binding(cfg,st,ticket,scope,today),rationale=text.strip())
        manifest = json.loads(raw)
        notes = manifest.setdefault("decision_notes",[])
        if len(notes)>=128:
            raise ValueError("Archive old decisions before adding more")
        notes.append(note)
        require_fresh(db,config(path))
        if path.read_bytes()!=raw:
            raise ValueError("Manifest changed. Review the decision again")
        private_write(output,json.dumps(manifest,indent=2)+"\n")
        return dict(output=str(output),source=note["source"],until=until)


def reviewed_revision(db,st,rule):
    """Full digest behind a resolved rule, whether it governs a record or one section."""
    spec = dict(source=rule["id"][4:],**({"section":rule["section"]} if "section" in rule else {}))
    return governing(db,st["versions"],spec)[0]


def decisions(db,cfg,st,ticket,scope,day,rules):
    current = binding(cfg,st,ticket,scope,day)
    for note in reversed(cfg.get("decision_notes",[])):
        rule = rules.get(note["field"])
        if (note["ticket"]==ticket and note["scope"]==scope and rule and
                date.fromisoformat(note["created"])<=day<date.fromisoformat(note["until"])<=date.fromisoformat(rule["until"])
                and note["binding"]==current and note["source"]==rule["id"]
                and note["revision"]==reviewed_revision(db,st,rule) and note["owner"]==rule["owner"]):
            yield {k:note[k] for k in ("field","owner","source","revision","created","until","rationale")}


OPS = {ast.GtE:">=",ast.LtE:"<=",ast.Lt:"<",ast.Gt:">",ast.Eq:"==",ast.NotEq:"!="}


def guards(db,cfg,st,ticket,scope,rules):
    for spec in cfg.get("guards",[]):
        if spec["ticket"]!=ticket or spec.get("scope",{})!=scope:
            continue
        rule = rules.get(spec["field"])
        item = dict(field=spec["field"],target=spec["target"],status="unknown")
        marker = spec["quote"]
        value = spec["expected"]
        if (not rule or spec["source"]!=rule["id"] or spec["revision"]!=reviewed_revision(db,st,rule)
                or type(value) is not int or spec["operator"] not in OPS.values()
                or not marker or rule["rule"].count(marker)!=1
                or re.findall(r"(?<!\w)-?\d+(?:\.\d+)?",marker)!=[str(value)]):
            yield dict(item,reason="Review the policy anchor")
            continue
        item.update(source=rule["id"],revision=spec["revision"],owner=rule["owner"],quote=marker,
                    variable=spec["variable"],expected=[spec["operator"],value])
        row = node(db,spec["target"])
        if (not row or row["kind"]!="symbol" or not row["origin"].endswith(CHECKED)
                or node(db,row["id"]+"/1~part")):
            yield dict(item,reason="Review the code anchor")
            continue
        found = comparisons(row,constants(db,row)).get(spec["variable"])
        if found:
            yield dict(item,status="match" if found[0]==item["expected"] else "drift",
                       observed=found[0],line=found[1],code_revision=row["rev"])
            continue
        yield dict(item,reason="Require one supported literal comparison")


def constants(db,row):
    """Whole numbers that the same file names once at its top, as {NAME: [value, line]}."""
    held = db.execute("SELECT data FROM outline WHERE origin=?",(row["origin"],)).fetchone()
    return (json.loads(held[0]) or {}).get("numbers",{}) if held else {}


def comparisons(row,numbers=()):
    """Variables compared with one whole number in an if condition or a return, as {name: ([operator, value], line)}."""
    if row["origin"].endswith(web.WEB):
        return web.comparisons(row["body"],row["line"],numbers)
    try:
        fn = ast.parse(dedent(row["body"])).body[0]
    except (SyntaxError,IndexError,RecursionError,ValueError):
        return {}
    matches = {}
    if isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
        # A single literal comparison inside an if condition of this function.
        stack = list(fn.body)
        # A name that the function assigns itself is not the constant at the top of the file.
        local = {n.id for n in ast.walk(fn) if isinstance(n,ast.Name) and not isinstance(n.ctx,ast.Load)}|{n.arg for n in ast.walk(fn) if isinstance(n,ast.arg)}
        while stack:
            n = stack.pop()
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda)):
                continue
            stack.extend(ast.iter_child_nodes(n))
            if isinstance(n,(ast.If,ast.Return)) and (test := n.test if isinstance(n,ast.If) else n.value) is not None:
                # Negation and disjunction can invert or bypass a comparison.
                terms = test.values if isinstance(test,ast.BoolOp) and isinstance(test.op,ast.And) else [test]
                for comp in ast.walk(test):
                    if isinstance(comp,ast.Compare) and isinstance(comp.left,ast.Name):
                        matches.setdefault(comp.left.id,[]).append(comp if comp in terms else None)
    result = {}
    for name,found in matches.items():
        comp = found[0]
        if len(found)==1 and comp is not None and len(comp.ops)==1:
            op,rhs = OPS.get(type(comp.ops[0])),comp.comparators[0]
            if op and isinstance(rhs,ast.Constant) and type(rhs.value) is int:
                result[name] = ([op,rhs.value],row["line"]+comp.lineno-1)
            elif op and isinstance(rhs,ast.Name) and rhs.id in numbers and rhs.id not in local:
                result[name] = ([op,numbers[rhs.id][0]],numbers[rhs.id][1])
    return result


def locate(db,target):
    """Find a reviewed target by file and name, so edits above it do not matter."""
    origin,_,name = target.partition("#")
    rows = db.execute("SELECT * FROM node WHERE origin=? AND name=? AND kind='symbol' AND id NOT LIKE '%~part' LIMIT 2",
                      (origin,name)).fetchall()
    return rows[0] if len(rows)==1 and not node(db,rows[0]["id"]+"/1~part") else None


def rule_checks(db,rules,cfg):
    """Take checks off resolved rules and compare each one with the code."""
    from .linking import measure
    for field,rule in rules.items():
        for link in rule.pop("checks",[]):
            yield dict(measure(cfg,link),field=field)
        spec = rule.pop("check",None)
        if not spec:
            continue
        item = dict(field=field,target=spec["target"],status="unknown",required=[spec["operator"],spec["expected"]])
        row = locate(db,spec["target"])
        if (rule["rule"].count(spec["quote"])!=1 or
                re.findall(r"(?<!\w)-?\d+(?:\.\d+)?",spec["quote"])!=[str(spec["expected"])]):
            yield dict(item,reason="Review the policy anchor")
            continue
        found = comparisons(row,constants(db,row)).get(spec["variable"]) if row and row["origin"].endswith(CHECKED) else None
        if not found:
            yield dict(item,reason="Review the code anchor")
            continue
        yield dict(item,status="match" if found[0]==item["required"] else "drift",variable=spec["variable"],
                   observed=found[0],line=found[1])


def inspect(db,cfg,st,ticket,scope,day,budget,op,observations=None):
    result = dict(snapshot=st["snapshot"],ticket=ticket,scope=scope,as_of=day.isoformat())
    try:
        check(db,cfg,st,ticket,scope,day)
    except ValueError as error:
        return fit(cfg,dict(result,status="clarify",reason=str(error)),None,budget)
    rules,_ = resolve(db,cfg,st,ticket,scope,day)
    if op=="decisions":
        return fit(cfg,dict(result,status="review",warning="Team rationale only. Current policy governs."),
                   decisions(db,cfg,st,ticket,scope,day,rules),budget)
    rows = list(guards(db,cfg,st,ticket,scope,rules))
    if observations:
        try:
            table = reviewed(cfg,st,ticket,scope,day)
            result["review"] = table["review"]
            checked = diff(st,table,day,*observations)
            result["outcomes"] = checked.get("counts",{})
            if "cases" not in checked:
                rows.append(dict(status="unknown",reason=checked["reason"]))
            for case in checked.get("cases",[]):
                outcome = case["outcome"]
                status = ("unknown" if outcome=="unknown" else "match"
                          if outcome in ("preserved","intended_change") else "drift")
                rows.append(dict(case=case["id"],status=status,outcome=outcome))
        except ValueError:
            rows.append(dict(status="unknown",reason="Review case bindings before comparison"))
    statuses = [r["status"] for r in rows]
    status = "drift" if "drift" in statuses else "unknown" if not rows or "unknown" in statuses else "match"
    result.update(status=status,unknown=statuses.count("unknown"),checked=len(rows),
                  warning="Limited to configured comparisons and supplied observations. Check semantics and run tests.")
    rows.sort(key=lambda r:["drift","unknown","match"].index(r["status"]))
    return fit(cfg,result,rows,budget)


def drift(path,ticket,scope,budget,base=None,candidate=None):
    if bool(base)!=bool(candidate) or not 128<=budget<=16000:
        raise ValueError("Use both observation files or neither and a valid budget")
    observations = (read_json(base),read_json(candidate)) if base else None
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(path)
        st = require_fresh(db,cfg)
        result = inspect(db,cfg,st,ticket,scope,date.today(),budget,"drift",observations)
        require_fresh(db,config(path))
        return canonical(result)
