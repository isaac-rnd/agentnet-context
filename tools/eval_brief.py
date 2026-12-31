"""Replay two fixed discovery paths on the same public ticket with local accounting."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import shutil

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.behavior import intent
from agentnet.engine import Engine
from agentnet.features import count
from agentnet.store import config, sync


def measure():
    with TemporaryDirectory() as folder:
        for rel in ("business.json","shop/returns.py","shop/test_returns.py","shop/README.md",
                    "records/request.md","records/change.md","records/policy.md","records/thread.md"):
            target=Path(folder)/rel
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT/"examples"/rel,target)
        path=Path(folder)/"business.json"
        sync(path)
        cfg=config(path)
        query=Engine(path).query
        kwargs=dict(scope={"product":"shop"},as_of="2026-12-31")
        baseline=[query("brief","RET-42",**kwargs)]
        original=json.loads(baseline[0])
        raw=query("examples","RET-42",budget=4000,**kwargs)
        combined=json.loads(raw)
        assert original["status"]==combined["status"]=="inspect"
        assert combined["snapshot"]==original["snapshot"]
        assert combined["task"]==original["task"]
        for name,rule in original["rules"].items():
            assert rule["rule"]==combined["rules"][name]["rule"]
        for idx,kind in enumerate(("symbol","test")):
            hit=next(r for r in original["evidence"] if r["kind"]==kind)
            baseline.append(query("inspect",hit["id"],snapshot=original["snapshot"],budget=3000))
            excerpt=combined["evidence"][idx]
            assert hit["id"]==excerpt["id"] and hit["via"]==excerpt["via"]
            assert not excerpt["clipped"] and json.loads(baseline[-1])["record"]["body"]==excerpt["excerpt"]
        rows=cfg["tables"][0]["cases"]
        assert len(rows)==len(combined["examples"])
        for example,packed in zip(rows,combined["examples"]):
            rebuilt=dict(zip(combined["example_columns"],packed,strict=True))
            assert rebuilt==dict(id=example["id"],before=example["before"],expected=example["expected"],
                                 intent=intent(example),**{"input."+k:v for k,v in example["input"].items()})
        return dict(ticket="RET-42",verified_examples=len(rows),
                    brief_and_two_inspections=dict(calls=len(baseline),local_units=sum(count(r,cfg) for r in baseline)),
                    brief_with_examples=dict(calls=1,local_units=count(raw,cfg)),
                    limitation="Scripted responses with different metadata. No model, usage trace or billing data.")


if __name__=="__main__":
    print(json.dumps(measure(),indent=2))
