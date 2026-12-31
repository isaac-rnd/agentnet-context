"""Challenge a reviewed table with one policy change at a time. No repository edits."""
import ast
from contextlib import closing
import copy
from datetime import date

from .behavior import check, read_json, reviewed
from .expressions import expression, parse
from .features import canonical, digest
from .store import config, connect, require_fresh


def variants(tree):
    flips = {ast.Lt:ast.LtE,ast.LtE:ast.Lt,ast.Gt:ast.GtE,ast.GtE:ast.Gt,
             ast.Eq:ast.NotEq,ast.NotEq:ast.Eq}
    for pos,node in enumerate(ast.walk(tree)):
        def clone():
            root=copy.deepcopy(tree)
            return root,list(ast.walk(root))[pos]
        if isinstance(node,ast.Compare):
            for i,op in enumerate(node.ops):
                root,edit=clone()
                edit.ops[i]=flips[type(op)]()
                yield "comparison",root
        elif isinstance(node,ast.BoolOp):
            root,edit=clone()
            edit.op=ast.Or() if isinstance(edit.op,ast.And) else ast.And()
            yield "and_or",root
            for i in range(len(node.values)):
                root,edit=clone()
                edit.values.pop(i)
                # Keep a valid two-operand BoolOp when reducing a binary guard.
                if len(edit.values)==1:
                    edit.values.append(copy.deepcopy(edit.values[0]))
                yield "drop_condition",root
        elif isinstance(node,ast.Constant) and type(node.value) is int:
            for delta in (-1,1):
                root,edit=clone()
                edit.value+=delta
                yield "threshold",root


def challenge(table, spec):
    from .expressions import grid
    draft=grid(spec)
    if (table["ticket"],table["scope"])!=(spec["ticket"],spec["scope"]):
        raise ValueError("Use the reviewed ticket and scope")
    tree=parse(spec["expected"],"eval").body
    names=spec["domains"]
    original=expression(tree,names)
    rows=table["cases"]
    seen={canonical(r["input"]) for r in rows}
    before=expression(parse(spec["before"],"eval").body,names)
    for r in rows:
        args=r["input"]
        if (args.keys()!=names.keys() or type(r["expected"]) is not bool
                or canonical(original(args))!=canonical(r["expected"])
                or canonical(before(args))!=canonical(r["before"])):
            raise ValueError("Resolve disagreements between the policy expression and reviewed outcomes")
    # Only suggest operator-supplied domain values. Avoid inventing impossible customers.
    extra=[r for r in draft["cases"] if canonical(r["input"]) not in seen]
    tests={r["id"]:set() for r in rows}
    detected,survivors,unchecked=[],[],[]
    total=0
    for kind,change in variants(tree):
        total+=1
        if total>96:
            raise ValueError("Split the policy into smaller decisions")
        run=expression(change,names)
        entry=dict(id=f"M{total:03}",kind=kind,expression=ast.unparse(change))
        killed=[]
        try:
            for row in rows:
                actual=run(row["input"])
                if type(actual) is not bool:
                    raise TypeError
                if actual!=row["expected"]:
                    killed.append(row["id"])
            if killed:
                detected.append(dict(entry,first=killed[0],count=len(killed)))
                for key in killed:
                    tests[key].add(entry["id"])
                continue
            for row in extra:
                actual=run(row["input"])
                if type(actual) is not bool or type(row["expected"]) is not bool:
                    raise TypeError
                if actual!=row["expected"]:
                    entry["suggestion"]=dict(input=row["input"],expected=row["expected"],mutant=actual)
                    break
            survivors.append(entry)
        except TypeError:
            unchecked.append(entry)
    remaining={r["id"] for r in detected}
    suite=[]
    while remaining:
        key=max(tests,key=lambda k:len(tests[k]&remaining))
        suite.append(dict(case=key,detects=sorted(tests[key]&remaining)))
        remaining.difference_update(tests[key])
    status="gaps" if any("suggestion" in r for r in survivors) else (
        "inconclusive" if not total or survivors or unchecked else "covered")
    return dict(status=status,review=table["review"],ticket=table["ticket"],scope=table["scope"],
                policy_expression=digest(spec),total=total,detected=detected,survivors=survivors,
                unchecked=unchecked,greedy_suite=suite,
                warning="Finite policy mutations only. Suggestions need independent approval. Survivors may be equivalent.")


def audit(path, source):
    spec=read_json(source,32000)
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg=config(path)
        st=require_fresh(db,cfg)
        day=date.today()
        ticket,scope=spec["ticket"],spec["scope"]
        check(db,cfg,st,ticket,scope,day)
        table=reviewed(cfg,st,ticket,scope,day)
        report=challenge(table,spec)
        require_fresh(db,config(path))
        return dict(report,snapshot=st["snapshot"])
