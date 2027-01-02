"""Factor reviewed outcomes into exact input sets and deliver likely next reads."""
from collections import defaultdict
from math import prod

from .anticipate import adapt
from .behavior import reviewed
from .engine import fit, generate, node
from .features import canonical, count
from .governance import decisions, inspect, rule_checks


def factor(rows):
    """Merge only disjoint products with every other axis and both outcomes equal."""
    columns=sorted(rows[0]["input"])
    if any(sorted(r["input"])!=columns for r in rows) or len(columns)>24:
        return None
    blocks=[([[r["input"][k]] for k in columns],r["before"],r["expected"]) for r in rows]
    for i in range(len(columns)):
        groups={}
        for axes,old,new in blocks:
            key=canonical([axes[:i]+axes[i+1:],old,new])
            if key in groups:
                groups[key][0][i].extend(axes[i])
            else:
                groups[key]=(axes,old,new)
        blocks=list(groups.values())
        for axes,_,_ in blocks:
            axes[i].sort(key=canonical)
    if sum(prod(map(len,axes)) for axes,_,_ in blocks)!=len(rows):
        raise ValueError("Invalid decision partition")
    return dict(columns=[*columns,"before","expected"],products=[[*axes,a,b] for axes,a,b in blocks],
                meaning="Every combination within a row was reviewed. Unlisted inputs are unknown.")


def focus(db,cfg,st,ticket,scope,day,budget):
    out=generate(db,cfg,st,"brief",ticket,scope,day,"graph",16000)
    if out["status"] not in ("inspect","unmapped"):
        return fit(cfg,out,None,budget)
    rows=out.pop("evidence")
    out["route"]="ticket"
    table=None
    if any(t["ticket"]==ticket for t in cfg.get("tables",[])):
        try:
            table=reviewed(cfg,st,ticket,scope,day)
        except ValueError as exc:
            return fit(cfg,dict(snapshot=st["snapshot"],status="clarify",questions=[str(exc)]),None,budget)
        cases=table["cases"]
        if any(row["expected"] is None for row in cases):
            return fit(cfg,dict(snapshot=st["snapshot"],status="clarify",
                                questions=["Resolve undecided examples with the rule owner."]),None,budget)
        partition=factor(cases)
        if partition is None or count(canonical(partition),cfg)>=count(canonical(cases),cfg):
            partition=dict(cases=cases)
        out.update(review=table["review"],case_count=len(cases),decisions=partition)
    notes=list(decisions(db,cfg,st,ticket,scope,day,out["rules"]))
    if notes:
        out["decision_context"]=notes
    checks=list(rule_checks(db,out["rules"],cfg))
    if checks:
        out["checks"]=checks
    if cfg.get("guards"):
        report=inspect(db,cfg,st,ticket,scope,day,16000,"drift")
        if report.get("checked") or report.get("status")=="incomplete":
            out["guard_check"]=report["status"]
    # Predict implementation first, then its likely caller test. Only select indexed records.
    ranked=dict(route="ticket",ticket=ticket,evidence=rows)
    adapt(db,cfg,ranked,ticket,scope,day)
    if ranked.get("adaptive"):
        out["adaptive"]=True
    pool=defaultdict(list)
    for row in rows:
        pool[row["kind"]].append(row)
    if table and table.get("target"):
        path,name=table["target"].split("#")
        out["target"]=table["target"]
        hits=db.execute("SELECT id,rev FROM node WHERE origin=? AND name=? AND kind='symbol' LIMIT 2",
                        ("repo/"+path,name)).fetchall()
        if len(hits)==1:
            key,rev=hits[0]
            pool["symbol"].insert(0,dict(id=key,kind="symbol",revision=rev[:12],basis="reviewed target"))
    if pool["symbol"]:
        anchor=pool["symbol"][0]["id"]
        callers={r[0] for r in db.execute("SELECT src FROM edge WHERE dst=? AND rel LIKE '%call%' LIMIT 256",
                                         (anchor,))}
        pool["test"].sort(key=lambda r:r["id"] not in callers)
    predicted=[]
    for kind in ("symbol","test"):
        if pool[kind]:
            hit=pool[kind][0]
            record=node(db,hit["id"])
            predicted.append(dict(hit,line=record["line"],excerpt=record["body"][:600],
                                  clipped=len(record["body"])>600 or bool(node(db,hit["id"]+"/1~part"))))
    out["prediction"]="Likely implementation and test. Verify candidates before editing."
    out["other_candidates"]=len({r["id"] for r in rows}-{p["id"] for p in predicted})
    return fit(cfg,out,predicted,budget)
