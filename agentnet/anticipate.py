"""Opt-in, local outcome feedback and bounded read-ahead for routed tasks."""
from contextlib import closing
from datetime import date
import json
import re
import secrets
import time

from .features import digest
from .store import config, connect, put, require_fresh


def domain(cfg):
    if cfg.get("intelligence"):
        return digest(cfg)


def intent(result, query, scope):
    # Rephrase a ticket freely. Free-text lookups must match after normalization.
    task = result.get("ticket") or " ".join(query.casefold().split())
    return digest([result["route"], task, scope])


def identity(row):
    return digest([row["id"], row["revision"]])


def adapt(db, cfg, result, query, scope, day):
    rows = result.get("evidence", [])
    if not cfg.get("intelligence") or len(rows)<2 or result.get("route")=="exact":
        return
    key = intent(result, query, scope)
    scores = dict(db.execute("""SELECT item,sum(vote) FROM outcomes
                              WHERE task=? AND day BETWEEN ? AND ? GROUP BY item""",
                             (key,day.toordinal()-29,day.toordinal())))
    if not any(scores.get(identity(row)) for row in rows):
        return
    def rank(pair):
        index,row = pair
        value = max(-2,min(2,scores.get(identity(row),0)))
        return index - 1.25*value
    rows[:] = [row for _,row in sorted(enumerate(rows),key=rank)]
    result["adaptive"] = True


def feedback(path, receipt=None, session=None, key=None, outcome=None):
    from .engine import node
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(path)
        state = require_fresh(db,cfg)
        if receipt is None:
            db.execute("DELETE FROM outcomes")
            db.execute("DELETE FROM receipts")
        else:
            if not domain(cfg) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}",session or ""):
                raise ValueError("Enable intelligence and supply an opaque session ID")
            prior = db.execute("SELECT data FROM receipts WHERE id=? AND expires>?",(receipt,time.time())).fetchone()
            data = json.loads(prior[0]) if prior else {}
            record = node(db,key)
            if (not record or data.get("snapshot")!=state["snapshot"] or not data.get("task")
                    or data.get("day")!=date.today().isoformat() or outcome not in ("accepted","rejected")):
                raise ValueError("Use an active receipt for the same index, date and a reviewed outcome")
            item = identity(dict(id=key,revision=record["rev"][:12]))
            if item not in data["items"]:
                raise ValueError("Select a code or test result shown by this receipt")
            today = date.today().toordinal()
            if db.execute("SELECT 1 FROM outcomes WHERE session=?",(digest(session),)).fetchone():
                raise ValueError("This session already contributed feedback")
            db.execute("INSERT INTO outcomes VALUES(?,?,?,?,?)",
                       (digest(session),data["task"],item,1 if outcome=="accepted" else -1,today))
            db.execute("""DELETE FROM outcomes WHERE day<? OR rowid IN
                       (SELECT rowid FROM outcomes ORDER BY rowid DESC LIMIT -1 OFFSET 2048)""",(today-29,))
        put(db,"learning_generation",secrets.token_hex(16))
        db.execute("DELETE FROM cache")
        require_fresh(db,config(path))
        db.commit()
        return dict(status="recorded" if receipt else "cleared")


def warm(engine, result, limit=2):
    """Warm the same validated reads the default MCP tools will issue."""
    if result["status"] in ("clarify","incomplete"):
        return []
    jobs = []
    code = [row for row in result.get("evidence",[]) if row["kind"] in ("symbol","test")]
    if code:
        jobs.append(("inspect",code[0]["id"],3000))
        if result["route"]=="exact" or len(code)==1:
            jobs.append(("impact",code[0]["id"],1500))
        else:
            jobs.append(("inspect",code[1]["id"],3000))
    prepared = []
    for op,key,budget in jobs[:limit]:
        try:
            response = json.loads(engine.query(op,key,budget=budget,snapshot=result["snapshot"]))
        except ValueError:
            # Prediction is optional. The caller rechecks freshness before delivery.
            continue
        if response.get("status")!="incomplete":
            prepared.append(dict(operation=op,id=key,budget=budget))
    return prepared


def prefetch(engine,query,scope,budget):
    result = json.loads(engine.query("route",query,scope=scope,budget=budget))
    jobs = warm(engine,result)
    with closing(connect(engine.path)) as db:
        if require_fresh(db,config(engine.path))["snapshot"]!=result["snapshot"]:
            raise ValueError("Refresh the task after an index change")
    return dict(status=result["status"],snapshot=result["snapshot"],prepared=jobs)
