"""Offline ticket review. A receipt is an unsigned proposal, never write authority."""
from contextlib import closing
from importlib.resources import files
import json
import os
from pathlib import Path
import time

from .engine import node
from .features import canonical, digest
from .relevance import analyze
from .store import config, connect, require_fresh


def reviews(db,cfg,state,ticket):
    for index,rule in enumerate(cfg.get("rules",[])):
        if ticket not in rule["tickets"]:
            continue
        key = "src/"+rule["source"]
        rows = db.execute("SELECT body,rev FROM node WHERE origin=? LIMIT 2",(key,)).fetchall()
        revision = state["versions"].get(key)
        complete = (len(rows)==1 and rows[0]["rev"]==revision and
                    digest(rows[0]["body"].encode())==revision)
        receipt = None
        if complete and revision!=rule["sha256"] and "access_file" not in cfg:
            receipt = dict(snapshot=state["snapshot"],ticket=ticket,index=index,
                           rule=digest(rule),source=rule["source"],before=rule["sha256"],after=revision)
        yield dict(rule=rule,text=rows[0]["body"] if complete else None,
                   revision=revision,receipt=receipt)


def private_write(output,text):
    with open(output,"x",encoding="utf8",opener=lambda path,flags: os.open(path,flags,0o600)) as f:
        f.write(text)


def export(path,ticket,output,*,scope=None,base=None,candidate=None):
    from .behavior import evaluate
    if bool(base)!=bool(candidate):
        raise ValueError("Supply both observation files or neither")
    comparison = evaluate(path,ticket,scope or {},base,candidate) if base else None
    if comparison:
        from .pr import markdown
        comparison["report"] = markdown(comparison)
    cfg = config(path)
    output = Path(output)
    roots = [Path(cfg["_root"]),*(Path(cfg["_base"])/p for p in cfg.get("repositories",{}).values())]
    if output.suffix.lower()!=".html" or any(output.resolve().is_relative_to(p.resolve()) for p in roots):
        raise ValueError("Choose a new private HTML file outside the checkouts")
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        state = require_fresh(db,cfg)
        if comparison and comparison["snapshot"]!=state["snapshot"]:
            raise ValueError("Snapshot changed. Retry export.")
        key = "src/"+ticket
        record = node(db,key)
        if not record or record["kind"]!="ticket":
            raise ValueError("Use an indexed ticket")
        rows,edges = analyze(db,{key:1},limit=60)
        for row in rows:
            item = dict(node(db,row["id"]))
            item["body"] = item["body"][:600]
            row.update(item)
        rules = list(reviews(db,cfg,state,ticket))
        data = dict(comparison=comparison,snapshot=state["snapshot"],ticket=ticket,rows=rows,edges=edges,rules=rules,
                    provider=state["provider"],synced=state["synced"],
                    cached=db.execute("SELECT COUNT(*) FROM cache WHERE expires>?",(time.time(),)).fetchone()[0])
        template = files("agentnet").joinpath("dashboard.html").read_text("utf8")
        payload = canonical(data).replace("&",r"\u0026").replace("<",r"\u003c")
        require_fresh(db,config(path))
        private_write(output,template.replace("@DATA@",payload))
    return dict(snapshot=state["snapshot"],nodes=len(rows),edges=len(edges),rules=len(rules))


def approve(path,receipt,output):
    path,output = Path(path).resolve(),Path(output)
    if output.parent.resolve()!=path.parent or output.suffix.lower()!=".json":
        raise ValueError("Write a new JSON manifest beside the original")
    proposal = json.loads(Path(receipt).read_text("utf8"))
    if not isinstance(proposal,dict) or not isinstance(proposal.get("ticket"),str):
        raise ValueError("Invalid review receipt")
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        raw = path.read_bytes()
        cfg = config(path)
        state = require_fresh(db,cfg)
        for item in reviews(db,cfg,state,proposal["ticket"]):
            if item["receipt"] and canonical(proposal)==canonical(item["receipt"]):
                document = json.loads(raw)
                rule = document["rules"][proposal["index"]]
                if rule!=item["rule"] or raw!=path.read_bytes():
                    raise ValueError("Manifest changed")
                rule["sha256"] = proposal["after"]
                require_fresh(db,config(path))
                private_write(output,json.dumps(document,indent=2,ensure_ascii=False)+"\n")
                return dict(output=str(output),source=proposal["source"],tickets=rule["tickets"],
                            revision=proposal["after"])
    raise ValueError("Stale or invalid receipt. Review the current dashboard.")
