"""Reviewed examples and offline comparison of externally observed behavior."""
from collections import Counter
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re

from .engine import fit, node, resolve
from .features import canonical, digest
from .scan import SENSITIVE_PATTERN
from .store import config, connect, require_fresh


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return obj


def read_json(path, limit=2_000_000):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Expected a bounded regular JSON file")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input too large")
    obj = json.loads(data.decode("utf8"), object_pairs_hook=unique)
    canonical(obj)  # Reject nonfinite numbers.
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    return obj


def scalar(value):
    return type(value) in (int, float, bool) or isinstance(value, str) and len(value) <= 256


def validate(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise ValueError("Supply 1..500 cases")
    ids, inputs = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "input", "before", "expected"}:
            raise ValueError("Each case needs id, input, before and expected")
        key, args = row["id"], row["input"]
        if not isinstance(key, str) or not re.fullmatch(r"[\w.-]{1,64}", key) or key in ids:
            raise ValueError("Invalid or duplicate case ID")
        if (not isinstance(args, dict) or not args or not all(scalar(v) for v in args.values())
                or any(re.search(r"(?i)password|secret|api[_-]?key|access[_-]?token",k) for k in args)
                or canonical(args) in inputs or not scalar(row["before"])
                or row["expected"] is not None and not scalar(row["expected"])
                or len(canonical(row)) > 1500 or SENSITIVE_PATTERN.search(canonical(row))):
            raise ValueError("Use unique, short, non-sensitive inputs and scalar outcomes")
        ids.add(key)
        inputs.add(canonical(args))


def active(cfg, ticket, scope, day):
    return [rule for rule in cfg.get("rules", []) if ticket in rule["tickets"]
            and date.fromisoformat(rule["from"]) <= day < date.fromisoformat(rule["until"])
            and rule.get("scope", {}).items() <= scope.items()]


def binding(cfg, st, ticket, scope, day):
    return digest([ticket, st["versions"].get("src/"+ticket), scope, active(cfg,ticket,scope,day)])


def reviewed(cfg, st, ticket, scope, day):
    candidates = [t for t in cfg.get("tables", []) if t["ticket"] == ticket and t["scope"] == scope]
    if len(candidates) != 1:
        raise ValueError("Review one case table for this exact ticket and scope")
    table = candidates[0]
    validate(table["cases"])
    if (table["binding"] != binding(cfg,st,ticket,scope,day)
            or table["review"] != digest({k:v for k,v in table.items() if k!="review"})):
        raise ValueError("Ticket, rule or table changed. Review the cases again.")
    return table


def check(db, cfg, st, ticket, scope, day):
    if not isinstance(scope,dict) or len(canonical(scope))>1000 or not all(isinstance(v,str) for v in scope.values()):
        raise ValueError("Scope must map fields to strings")
    task = node(db, "src/"+ticket)
    if not task or task["kind"] != "ticket" or node(db,"src/"+ticket+"/1~part"):
        raise ValueError("Use a single indexed ticket section")
    _, problems = resolve(db,cfg,st,ticket,scope,day)
    if problems:
        raise ValueError(" ".join(problems))


def review(path, draft, output, target=None):
    from .dashboard import private_write
    path, output = Path(path).resolve(), Path(output)
    if output.parent.resolve() != path.parent or output.suffix.lower() != ".json":
        raise ValueError("Write a new manifest beside the current one")
    table = read_json(draft)
    if set(table) != {"ticket","scope","runner","cases"} or not isinstance(table["runner"],str) or not re.fullmatch(
            r"[A-Za-z0-9_./@-]{1,100}",table["runner"]):
        raise ValueError("Specify ticket, scope, a versioned runner and cases")
    validate(table["cases"])
    ticket, scope, day = table["ticket"], table["scope"], date.today()
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        doc = read_json(path)
        cfg = config(path)
        st = require_fresh(db,cfg)
        check(db,cfg,st,ticket,scope,day)
        table["binding"] = binding(cfg,st,ticket,scope,day)
        if target is not None:
            from .preflight import bind
            bind(cfg,st,table,target)
        table["review"] = digest(table)
        if doc != read_json(path):
            raise ValueError("Manifest changed during review")
        doc["tables"] = [t for t in doc.get("tables",[])
                         if (t["ticket"],t["scope"]) != (ticket,scope)] + [table]
        require_fresh(db,config(path))
        private_write(output,json.dumps(doc,indent=2,ensure_ascii=False)+"\n")
        return dict(output=str(output),cases=len(table["cases"]),review=table["review"])


def intent(case):
    if case["expected"] is None:
        return "unresolved"
    return "preserve" if canonical(case["expected"]) == canonical(case["before"]) else "change"


def enrich(db, cfg, st, out, items, day, budget):
    try:
        table = reviewed(cfg,st,out["ticket"],out["scope"],day)
    except ValueError as exc:
        return fit(cfg,dict(snapshot=st["snapshot"],status="clarify",questions=[str(exc)]),None,budget)
    out["examples"] = [dict(row,intent=intent(row)) for row in table["cases"]]
    out.update(review=table["review"],runner=table["runner"])
    for rule in active(cfg,out["ticket"],out["scope"],day):
        out["rules"][rule["field"]].update({"from":rule["from"],"scope":rule.get("scope",{}),
                                             "revision":rule["sha256"]})
    if any(row["intent"]=="unresolved" for row in out["examples"]):
        out.update(status="clarify",questions=["Resolve the undecided cases with the rule owner."])
    # Reuse field names when the examples have a single input schema.
    rows = out["examples"]
    columns = sorted(rows[0]["input"])
    if all(sorted(r["input"]) == columns for r in rows):
        out["example_columns"] = ["id", *("input."+k for k in columns), "before","expected","intent"]
        out["examples"] = [[r["id"],*(r["input"][k] for k in columns),
                            r["before"],r["expected"],r["intent"]] for r in rows]
    excerpts = []
    for kind in ("symbol","test"):
        hit = next((x for x in items if x["kind"] == kind),None)
        if hit:
            record = node(db,hit["id"])
            excerpts.append(dict(hit,excerpt=record["body"][:600],line=record["line"],
                                 clipped=len(record["body"])>600 or bool(node(db,hit["id"]+"/1~part"))))
    out.update(evidence=excerpts,other_candidates=len(items)-len(excerpts))
    return fit(cfg,out,None,budget)


def make_plan(st, table, day, base=None):
    # The snapshot includes HEADs, indexed working-tree bytes and manifest.
    return dict(ticket=table["ticket"],scope=table["scope"],review=table["review"],
                runner=table["runner"],as_of=day.isoformat(),snapshot=st["snapshot"],head=st["head"],
                inputs={r["id"]:r["input"] for r in table["cases"]},
                base=digest(base) if base is not None else None,results={})


def compatible(plan, run, *, baseline=False):
    if not isinstance(run,dict) or set(run)!=set(plan) or not isinstance(run.get("results"),dict):
        return False
    if not run["results"].keys() <= plan["inputs"].keys():
        return False
    if baseline:
        if not re.fullmatch("[0-9a-f]{24}",str(run["snapshot"])) or run["base"] is not None:
            return False
        plan = dict(plan,snapshot=run["snapshot"],head=run["head"],base=None)
    return canonical(plan)==canonical(dict(run,results={}))


def observed(run, key):
    entry = run["results"].get(key)
    if (isinstance(entry,dict) and set(entry)=={"status","value"}
            and entry["status"]=="ok" and scalar(entry["value"])):
        return entry["value"]
    return None


def classify(case, before, after):
    if None in (case["expected"],before,after):
        return "unknown"
    old, new, expected = map(canonical,(before,after,case["expected"]))
    if old != canonical(case["before"]):
        return "existing_violation" if old==new!=expected else "unknown"
    if new == expected:
        return "preserved" if old==new else "intended_change"
    return "missed_change" if old==new else "unexpected_change"


def diff(st, table, day, base, candidate):
    plan = make_plan(st,table,day,base)
    out = dict(snapshot=st["snapshot"],ticket=table["ticket"],review=table["review"],
               scope=table["scope"],runner=table["runner"],as_of=day.isoformat())
    if not compatible(plan,base,baseline=True) or not compatible(plan,candidate):
        return dict(out,status="unknown",reason="Observation binding mismatch. Rebuild the plans.")
    rows = []
    for case in table["cases"]:
        before, after = observed(base,case["id"]),observed(candidate,case["id"])
        rows.append(dict(case,base=before,candidate=after,outcome=classify(case,before,after)))
    priority = ["unexpected_change","missed_change","existing_violation","unknown","intended_change","preserved"]
    rows.sort(key=lambda r:priority.index(r["outcome"]))
    counts = Counter(r["outcome"] for r in rows)
    status = "fail" if any(counts[k] for k in priority[:3]) else "unknown" if counts["unknown"] else "pass"
    return dict(out,status=status,counts=dict(counts),base_snapshot=base["snapshot"],cases=rows,
                warning="Only supplied observations are compared. Runner identity and execution are unverified.")


def evaluate(path,ticket,scope,base=None,candidate=None,*,budget=None):
    day = date.today()
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(path)
        st = require_fresh(db,cfg)
        check(db,cfg,st,ticket,scope,day)
        table = reviewed(cfg,st,ticket,scope,day)
        previous = read_json(base) if base else None
        if candidate is not None:
            result = diff(st,table,day,previous,read_json(candidate))
            if budget is not None:
                if not 128 <= budget <= 16000:
                    raise ValueError("Invalid budget")
                rows = result.pop("cases",None)
                if rows:
                    result["first_case"] = rows[0]
                    rows = rows[1:]
                result = fit(cfg,result,rows,budget)
        else:
            result = make_plan(st,table,day,previous)
            if previous is not None and not compatible(result,previous,baseline=True):
                raise ValueError("Baseline does not match this table, scope, runner or day")
        require_fresh(db,config(path))
        return result
