"""Offline routing replay and cross-repository policy checks. No model or provider calls."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.adaptive import assist,prompt
from agentnet.store import sync
from agentnet.features import digest


def network(work):
    """Move a policy boundary and test graph, code and policy in one isolated fixture."""
    folder=work/"network"
    shutil.copytree(ROOT/"examples",folder,ignore=shutil.ignore_patterns(".agentnet","__pycache__"))
    file=folder/"autonomous.json"
    original=json.loads(file.read_text())
    policy=folder/"records/event-rule.md"
    text=policy.read_text()
    source=folder/"orders/dispatch.py"
    code=source.read_text()
    counts=Counter()
    for threshold in (30,45,75):
        cfg=json.loads(file.read_text())
        quote=text.replace("45 minutes",f"{threshold} minutes")
        policy.write_bytes(quote.encode())
        revision=digest(policy.read_bytes())
        cfg["rules"][0]["sha256"]=revision
        guard=cfg["guards"][0]
        guard.update(expected=threshold,revision=revision,quote=quote.partition(".")[0]+".")
        cfg.pop("decision_notes",None)
        file.write_text(json.dumps(cfg))
        for delta in (-1,0,1):
            source.write_text(code.replace(">= 60",f">= {threshold+delta}"))
            sync(file)
            result=assist(file,"Implement OPS-12")
            rule=result["prefix"]["rules"]["alert_time"]
            ctx=result["context"]
            expected="drift" if delta else "match"
            assert result["status"]=="inspect" and rule["id"]=="src/SLA-3"
            assert rule["revision"]==revision[:16] and rule["rule"]==quote
            assert ctx["guard_check"]==expected and ctx["impact"]["downstream"]==["alerts","delivery"]
            assert ctx["evidence"][0]["checkout_path"]=="dispatch.py"
            repeat=assist(file,"Review OPS-12",since=result["fingerprint"])
            assert repeat["status"]=="reuse" and not prompt(repeat)
            counts[expected]+=1
    policy.write_text("Pending approval")
    sync(file)
    assert assist(file,"OPS-12",since=result["fingerprint"])["status"]=="clarify"
    return dict(repositories=1+len(original["repositories"]),cases=sum(counts.values()),**counts,
                repeat_prompts_empty=sum(counts.values()),unapproved_revision="clarify")


def replay(directory,work):
    from probe_releases import unpack
    tasks=json.loads((ROOT/"tools/adaptive_tasks.json").read_text())
    totals=Counter()
    for project in sorted({r["project"] for r in tasks}):
        root=unpack(directory,project,work)
        manifest=work/(project+".json")
        manifest.write_text(json.dumps(dict(root=root.name,allow_folder=True)))
        sync(manifest)
        for r in tasks:
            if r["project"]!=project:
                continue
            reply=assist(manifest,r["task"])
            if reply["status"]=="bypass":
                assert prompt(reply)==""
            totals[reply.get("mode",reply["status"])]+=1
    return dict(tasks=len(tasks),decisions=dict(totals))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archives",type=Path,help="Folder with three verified release tarballs")
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        work=Path(tmp)
        data=dict(synthetic=network(work),live_client_runs=0)
        if args.archives:
            data["routing"]=replay(args.archives,work)
        print(json.dumps(data,indent=2))
