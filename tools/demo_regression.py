"""Run six single-fault variants of the bundled synthetic shop, never a user project."""
import argparse
from itertools import product
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.behavior import evaluate,review
from agentnet.pr import render
from agentnet.regression import select
from agentnet.store import sync
from tools.demo_behavior import SHOP, RETURNS, COLLECT

FAULTS = {
    "region":("region == 'north' and ",""),
    "membership":("member and ",""),
    "switch":(" and pilot",""),
    "boundary":("30 if","29 if"),
    "final":("not final_sale and ",""),
    "negative":("0 <= days","days")
}


def cases():
    flags=[True,False]
    for i,(age,region,member,final,pilot) in enumerate(product(
            [15,30,31,14,29,0,-1],["south","north"],flags,[False,True],flags)):
        before=not final and age in range(15)
        extended=not final and age in range(15,31) and (region,member,pilot)==("north",True,True)
        yield dict(id=f"C{i+1:03}",input=dict(days=age,region=region,member=member,
                   final_sale=final,pilot=pilot),before=before,expected=before or extended)


def build(folder):
    folder.mkdir(mode=0o700)
    for rel in ("agentnet.json","shop/returns.py","shop/test_returns.py","shop/README.md",
                "records/request.md","records/change.md","records/policy.md","records/thread.md"):
        target=folder/rel
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/"examples"/rel,target)
    ticket,scope="RET-42",{"product":"shop"}
    draft=folder/"grid.json"
    draft.write_text(json.dumps(dict(ticket=ticket,scope=scope,runner="returns-grid/1",cases=list(cases()))))
    manifest=folder/"reviewed.json"
    sync(folder/"agentnet.json")
    review(folder/"agentnet.json",draft,manifest)
    base=folder/"base.json"
    correct=folder/"reference.json"

    def run(file,source=None):
        if source:
            (folder/"shop/returns.py").write_text(source)
        sync(manifest)
        plan=evaluate(manifest,ticket,scope,base if source else None)
        observations=subprocess.check_output([sys.executable,"-B","-c",RETURNS+COLLECT],cwd=folder/"shop",
                                      input=json.dumps(plan["inputs"]),text=True,timeout=15)
        plan["results"]=json.loads(observations)
        file.write_text(json.dumps(plan,indent=2))
        return plan

    run(base)
    run(correct,SHOP)
    assert evaluate(manifest,ticket,scope,base,correct)["status"]=="pass"
    mutants=[]
    names={}
    for name,(old,new) in FAULTS.items():
        file=folder/("variant-"+name+".json")
        observed=run(file,SHOP.replace(old,new))
        names[observed["snapshot"]]=name
        mutants.append(file)
        assert evaluate(manifest,ticket,scope,base,file)["status"]=="fail"
    # Leave the missing-region fault active for PR and MCP review.
    (folder/"shop/returns.py").write_text(SHOP.replace(*FAULTS["region"]))
    sync(manifest)
    result=select(manifest,ticket,scope,base,correct,mutants)
    assert result["method"]=="exact" and result["detected"]==len(result["selected"])==6
    status,report=render(manifest,ticket,scope,base,mutants[0])
    assert status=="fail"
    (folder/"review.md").write_text(report,encoding="utf8")
    inputs={r["id"]:r["input"] for r in cases()}
    return [dict(id=r["id"],input=inputs[r["id"]],detects=[names[k] for k in r["detects"]])
            for r in result["selected"]]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--keep",type=Path)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        print(json.dumps(build(args.keep.resolve() if args.keep else Path(tmp)/"demo"),indent=2))
