"""Select reviewed cases that distinguish supplied variants from a passing reference."""
from contextlib import closing
from datetime import date
import re

from .behavior import check, reviewed, make_plan, compatible, observed, read_json
from .features import canonical
from .store import config, connect, require_fresh


def cover(hits, always=()):
    """Minimum cardinality for small fault sets. Deterministic greedy fallback."""
    fixed = set(always)
    if fixed-hits.keys():
        raise ValueError("Unknown required case")
    remain = set().union(*hits.values()) - set().union(*(hits[k] for k in fixed))
    keys = sorted(k for k in hits if k not in fixed and hits[k] & remain)
    if len(remain) <= 14:
        index = {fault:1<<i for i,fault in enumerate(sorted(remain))}
        best = {0:()}
        for key in keys:
            mask = sum(index[f] for f in hits[key] & remain)
            for current,chosen in list(best.items()):
                target = current | mask
                if target not in best or len(best[target]) > len(chosen)+1:
                    best[target] = chosen+(key,)
        return sorted(fixed.union(best[sum(index.values())])), "exact"
    chosen = []
    while remain:
        key = max(keys,key=lambda k:len(hits[k]&remain))
        chosen.append(key)
        remain -= hits[key]
    return sorted(fixed.union(chosen)), "greedy"


def historical(plan,run):
    if not isinstance(run.get("snapshot"),str) or not re.fullmatch("[a-f0-9]{24}",run["snapshot"]):
        return False
    return compatible(dict(plan,snapshot=run["snapshot"],head=run.get("head")),run)


def select(path,ticket,scope,base,reference,mutants,always=()):
    if not 1<=len(mutants)<=128:
        raise ValueError("Use 1..128 distinct variant observations")
    base,reference = read_json(base),read_json(reference)
    day=date.today()
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg=config(path)
        st=require_fresh(db,cfg)
        check(db,cfg,st,ticket,scope,day)
        table=reviewed(cfg,st,ticket,scope,day)
        plan=make_plan(st,table,day,base)
        if not compatible(plan,base,baseline=True) or not historical(plan,reference):
            raise ValueError("Use matching base and reference observations")
        hits={r["id"]:set() for r in table["cases"]}
        for row in table["cases"]:
            if (row["expected"] is None or canonical(observed(base,row["id"]))!=canonical(row["before"])
                    or canonical(observed(reference,row["id"]))!=canonical(row["expected"])):
                raise ValueError("Require resolved cases, the reviewed baseline and a fully passing reference")
        seen={reference["snapshot"]}
        survivors,unknown=[],[]
        for file in mutants:
            variant=read_json(file)
            if not historical(plan,variant) or variant["snapshot"] in seen:
                raise ValueError("Use distinct variant snapshots with matching inputs, runner, review and baseline")
            key=variant["snapshot"]
            seen.add(key)
            detected=False
            missing=False
            for row in table["cases"]:
                value=observed(variant,row["id"])
                if value is None:
                    missing=True
                elif canonical(value)!=canonical(row["expected"]):
                    detected=True
                    hits[row["id"]].add(key)
            if missing:
                unknown.append(key)
            elif not detected:
                survivors.append(key)
        selected,method=cover(hits,always)
        result=dict(status="partial" if unknown or survivors else "covered",method=method,
                    total_cases=len(hits),variants=len(mutants),detected=len(set().union(*hits.values())),
                    ticket=ticket,scope=scope,review=table["review"],reference=reference["snapshot"],
                    selected=[dict(id=k,detects=sorted(hits[k]),required=k in always) for k in selected],
                    incomplete_variants=unknown,survivors=survivors,
                    warning="Historical observations only. Keep mandatory CI and independent tests.")
        require_fresh(db,config(path))
        return result
