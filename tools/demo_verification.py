"""Reproduce the v1.2 policy compression, mutation and missing-boundary experiments."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.behavior import read_json, review
from agentnet.engine import Engine
from agentnet.features import count,canonical
from agentnet.mutation import audit
from agentnet.store import config,sync
from tools.demo_preflight import prepare

GRID=ROOT/"examples/cases/returns-grid.json"


def experiment(folder):
    path=prepare(folder)
    cfg=config(path)
    engine=Engine(path)
    query=dict(q="RET-42",scope={"product":"shop"},budget=16000)
    expanded=engine.query("examples",**query)
    brief=engine.query("focus",**query)
    response=json.loads(brief)
    assert json.loads(expanded)["status"]==response["status"]=="inspect"
    assert len(json.loads(expanded)["examples"])==response["case_count"]==112
    draft=read_json(folder/"grid.json")
    draft["cases"]=[r for r in draft["cases"] if r["input"]["days"]!=30]
    small=folder/"short.json"
    small.write_text(canonical(draft),encoding="utf8")
    partial=folder/"partial.json"
    review(folder/"agentnet.json",small,partial,"returns.py#return_allowed")
    sync(partial)
    reports=[audit(p,GRID) for p in (partial,path)]
    runs=[]
    for report in reports:
        runs.append(dict(status=report["status"],total=report["total"],detected=len(report["detected"]),
                         survivors=report["survivors"],suite=[r["case"] for r in report["greedy_suite"]]))
    assert runs[0]["status"]=="gaps" and runs[1]["detected"]==22
    return dict(expanded=count(expanded,cfg),focus=count(brief,cfg),groups=len(response["decisions"]["products"]),
                cases=response["case_count"],runs=runs)


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(experiment(Path(folder)/"demo"),indent=2))
