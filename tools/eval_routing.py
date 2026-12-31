"""Replay routed reads, reconstruct chained deltas and compare fixed search modes."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.engine import Engine
from agentnet.features import canonical,count
from agentnet.routing import deliver
from agentnet.store import connect,sync
from tools.eval_large import INPUTS

MORE={
 "flask-3.1.1":{
    "Convert a view return value to a response object":"flask/app.py:1129#make_response",
    "Build a URL to an endpoint with the given values":"flask/app.py:1003#url_for",
    "ensure_sync":"flask/app.py:966#ensure_sync",
    "register_blueprint":"flask/sansio/app.py:570#register_blueprint"},
 "jinja2-3.1.6":{
    "Load the first template that exists from a list":"jinja2/environment.py:1019#select_template",
    "Stream the rendering result one string at a time":"jinja2/environment.py:1326#generate",
    "is_undefined":"jinja2/utils.py:104#is_undefined",
    "render_async":"jinja2/environment.py:1297#render_async"},
 "pytest-8.4.2":{
    "Iterate over markers of the node matching a name":"_pytest/nodes.py:338#iter_markers",
    "Choose test paths from arguments and configuration":"_pytest/config/__init__.py:1340#_decide_args",
    "bestrelpath":"_pytest/pathlib.py:1019#bestrelpath",
    "resolve_package_path":"_pytest/pathlib.py:839#resolve_package_path"}
}


def restore(old,new):
    if new["delivery"]=="full":
        return new
    assert new["since"]==old["receipt"]
    rows=dict(zip(new["positions"],new["evidence"],strict=True))
    for i,j in new["reuse"]:
        assert j not in new["dropped"] and i not in rows
        rows[i]=old["evidence"][j]
    data=dict(new,evidence=[rows[i] for i in range(len(rows))])
    if new.get("reuse_examples"):
        for k in ("example_columns","examples"):
            if k in old:
                data[k]=old[k]
    return data


def replay():
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for rel in ("business.json","shop/returns.py","shop/test_returns.py","shop/README.md",
                    "records/request.md","records/change.md","records/policy.md","records/thread.md"):
            target=folder/rel
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT/"examples"/rel,target)
        path=folder/"business.json"
        sync(path)
        engine=Engine(path)
        def ask(since=None):
            return json.loads(deliver(engine,"RET-42",{"product":"shop"},since=since))
        initial=prior=ask()
        totals=[]
        for action in ("unchanged","edit","remove"):
            if action=="edit":
                code=folder/"shop/returns.py"
                code.write_text(code.read_text().replace("14","15"))
            if action=="remove":
                (folder/"shop/test_returns.py").unlink()
            sync(path)
            full,partial=ask(),ask(prior["receipt"])
            prior=restore(prior,partial)
            for key in full.keys()-{"delivery","receipt"}:
                assert prior[key]==full[key],key
            totals.append(dict(action=action,full=count(canonical(full),{}),delta=count(canonical(partial),{}),
                              evidence_sent=len(partial["evidence"]),repeated=partial.get("repeated",False)))
        return dict(first=count(canonical(initial),{}),followups=totals)


def compare(archives):
    records=[]
    for name,(checksum,tasks) in INPUTS.items():
        archive=archives/(name+".tar.gz")
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=checksum:
            raise ValueError("Unexpected archive")
        with TemporaryDirectory() as tmp:
            with tarfile.open(archive) as tar:
                tar.extractall(tmp,filter="data")
            path=Path(tmp)/"agentnet.json"
            path.write_text(json.dumps(dict(root=name+"/src",allow_folder=True,sources=[],rules=[])))
            sync(path)
            engine=Engine(path)
            with closing(connect(path)) as db:
                for key in MORE[name].values():
                    if not db.execute("SELECT 1 FROM node WHERE id=?",("repo/"+key,)).fetchone():
                        raise ValueError("Missing "+key)
            for q,target in {**tasks,**MORE[name]}.items():
                row=dict(package=name,query=q,target=target,group="original" if q in tasks else
                         "identifier" if " " not in q else "new prose",rank={},units={})
                for mode in ("lexical","flat","graph","route"):
                    raw=(deliver(engine,q,budget=6000) if mode=="route"
                         else engine.query("search",q,mode=mode,budget=6000))
                    result=json.loads(raw)
                    if mode=="route":
                        row["strategy"]=result["route"]
                    row["units"][mode]=count(raw,{})
                    row["rank"][mode]=next((i for i,r in enumerate(result["evidence"][:10],1)
                                           if r["id"]=="repo/"+target or r["id"].startswith("repo/"+target+"/")),None)
                records.append(row)
    return records


if __name__=="__main__":
    data={"replay":replay()}
    if len(sys.argv)>1:
        data["lookups"]=compare(Path(sys.argv[1]))
    print(json.dumps(data,indent=2))
