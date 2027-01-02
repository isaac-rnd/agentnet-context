"""Deterministic routing, one clarification at a time, and opt-in response deltas."""
from collections import defaultdict
from contextlib import closing
import json
import re
import secrets
import time

from .behavior import active
from .connectors import remote
from .discovery import QUANTITY, signature, statements
from .engine import evidence, fit, generate, node
from .features import canonical, count, digest
from .store import config, connect, governed_tickets, governing, require_fresh

DEPENDENCY = re.compile(r"\b(callers?|callees?|calls?|depends?|dependencies|imports?|impact|downstream|upstream|affected)\b",re.I)


def question(db,cfg,st,ticket,scope,day,result):
    """Only quote active, digest-matched, single-section policies."""
    if result["status"]!="clarify":
        return result
    for problem in result.get("questions",[]):
        if problem.startswith("Specify "):
            field = problem[8:].rstrip(".").split(", ")[0]
            return dict(result,clarification=dict(reason="missing_scope",field=field,
                        question=f"Which {field} should the change apply to?"))
    seen = defaultdict(list)
    for rule in active(cfg,ticket,scope,day):
        key = "src/"+rule["source"]
        revision,text = governing(db,st["versions"],rule)
        if rule["sha256"]!=revision or text is None:
            continue
        for line,quote in statements(text):
            sig=signature(quote)
            if not sig:
                continue
            template,negative,values=sig
            item=dict(source=key,owner=rule["owner"],line=line,quote=quote,revision=rule["sha256"][:16])
            for prior,polarity,old in seen[template]:
                if values==old and negative!=polarity:
                    prompt="Which of these opposing obligations should apply to this ticket?"
                elif values and old and values!=old and not (negative or polarity):
                    early,late=(prior,item) if old<values else (item,prior)
                    a=QUANTITY.search(early["quote"])[0]
                    b=QUANTITY.search(late["quote"])[0]
                    prompt=f"At {a}, should the requirement already apply, or should it wait until {b}?"
                else:
                    continue
                return dict(result,clarification=dict(reason="conflict",question=prompt,sources=[prior,item]))
            seen[template].append((item,negative,values))
    table=result.get("examples",[])
    for row in table:
        if isinstance(row,list):
            unpacked=dict(zip(result["example_columns"],row))
            row=dict(intent=unpacked["intent"],id=unpacked["id"],
                     input={k[6:]:v for k,v in unpacked.items() if k.startswith("input.")})
        if row["intent"]=="unresolved":
            return dict(result,clarification=dict(reason="undecided_case",case=row["id"],input=row["input"],
                        question="Which outcome should the rule owner require for this input?"))
    return dict(result,clarification=dict(reason="review",question="Which reviewed rule or table should govern this change?"))


def route(db,cfg,st,q,scope,day,budget):
    q=q.strip()
    if not q:
        raise ValueError("Supply a query")
    words=set(re.findall(r"[\w]+(?:-[\w]+)*",q))
    tickets=sorted(governed_tickets(cfg) & words)
    out=dict(snapshot=st["snapshot"])
    inner=max(128,budget-160)
    if len(tickets)>1:
        out.update(status="clarify",route="ticket",clarification=dict(reason="several_tickets",
                   question="Which single ticket should govern this change?",tickets=tickets))
    elif tickets:
        ticket=tickets[0]
        examples=any(t["ticket"]==ticket for t in cfg.get("tables",[]))
        result=generate(db,cfg,st,"examples" if examples else "brief",ticket,scope,day,"graph",inner)
        out=question(db,cfg,st,ticket,scope,day,result)
        out.update(route="ticket",reason="Configured ticket with reviewed cases" if examples else "Configured ticket")
    else:
        direct=node(db,q) or node(db,"src/"+q)
        dependency=DEPENDENCY.search(q)
        matches=[]
        if not direct:
            names=re.findall(r"[\w$]+",q)
            if len(names)==1 or dependency:
                for name in dict.fromkeys(names):
                    if dependency and (DEPENDENCY.fullmatch(name) or name.lower() in
                                       {"what","where","of","who","the","which","are","on","does","is","to","for"}):
                        continue
                    matches.extend(db.execute("SELECT id FROM node WHERE name=? AND kind IN ('symbol','test') AND id NOT LIKE '%~part' ORDER BY id LIMIT 9",(name,)))
                    if len(matches)>8:
                        break
        if direct or matches and not dependency:
            keys=[direct["id"]] if direct else [m[0] for m in matches[:8]]
            out.update(status="review",route="exact",reason="Indexed ID or symbol name",
                       more_matches=len(matches)>8,warning="Discovery only. Verify before editing.")
            hits=[evidence(node(db,k),[],True) for k in keys]
            if len(hits)==1 and hits[0]["kind"] in ("symbol","test") and not keys[0].endswith("~part"):
                record=node(db,keys[0])
                whole=db.execute("SELECT body FROM full_unit WHERE id=?",(keys[0],)).fetchone()
                body=whole[0] if whole else record["body"]
                if whole or not node(db,keys[0]+"/1~part"):
                    item=dict(hits[0],excerpt=body,complete_unit=True,line=record["line"],file=record["origin"])
                    # Graph IDs are namespaced. A file reader needs a path relative to its checkout.
                    # Secondary checkout origins must never be offered as primary paths.
                    if record["origin"].startswith("repo/"):
                        item["checkout_path"]=record["origin"].removeprefix("repo/")
                    full=fit(cfg,dict(out),[item],inner)
                    if full.get("evidence"):
                        return full
                hits[0]["complete_unit"]=False
            return fit(cfg,out,hits,inner)
        if dependency and len(matches)==1:
            key=matches[0][0]
            out=generate(db,cfg,st,"impact",key,scope,day,"graph",inner)
            out.update(route="impact",reason="Dependency question with a unique symbol",anchor=key)
        else:
            if dependency:
                mode="graph"
            elif cfg["provider"]!="hash" and len(words)>1:
                mode="flat"
            else:
                mode="lexical"
            out=generate(db,cfg,st,"search",q,scope,day,mode,inner)
            out.setdefault("status","review")
            out.update(route=mode,reason={"graph":"Dependency search","flat":"Lexical and semantic search",
                                         "lexical":"Term lookup"}[mode])
    if tickets and out.get("rules") and out.get("status") in ("inspect","unmapped"):
        from .governance import decisions, inspect, rule_checks
        checks=list(rule_checks(db,out["rules"],cfg))
        if checks:
            out["checks"]=checks
        notes=list(decisions(db,cfg,st,ticket,scope,day,out["rules"]))
        if notes:
            out["decision_context"]=notes
        if cfg.get("guards"):
            report=inspect(db,cfg,st,ticket,scope,day,budget,"drift")
            if report.get("checked"):
                out["guard_check"]=report["status"]
    from .anticipate import adapt
    adapt(db,cfg,out,q,scope,day)
    # Added routing fields must also count toward the response budget.
    return fit(cfg,out,None,budget)


def pack(result):
    return dict(snapshot=result["snapshot"],fingerprint=digest(result),
                evidence=[digest(row) for row in result.get("evidence",[])],
                examples=digest([result.get("example_columns"),result.get("examples")]))


def difference(result, previous, current, since):
    delta=dict(result,delivery="delta",since=since)
    old={key:i for i,key in enumerate(previous["evidence"])}
    reuse, changed, dropped = [], [], set(old.values())
    for i,key in enumerate(current["evidence"]):
        if key in old:
            reuse.append([i,old[key]])
            dropped.discard(old[key])
        else:
            changed.append(i)
    delta.update(reuse=reuse,positions=changed,dropped=sorted(dropped),
                 evidence=[result["evidence"][i] for i in changed])
    if "examples" in result and previous["examples"]==current["examples"]:
        delta.pop("examples")
        delta.pop("example_columns",None)
        delta["reuse_examples"]=True
    if current["fingerprint"]==previous["fingerprint"]:
        delta.update(repeated=True,hint="Unchanged. Reuse prior evidence or omit since to refresh.")
    return delta


def deliver(engine,query,scope=None,budget=4000,since=None):
    """Receipts contain fingerprints, never prior source text. Check the live gate again."""
    if since is not None and not re.fullmatch("[0-9a-f]{32}",since):
        raise ValueError("Invalid receipt")
    result=json.loads(engine.query("route",query,scope=scope,budget=budget))
    if result["status"] in ("incomplete","clarify"):
        return canonical(result)
    from .anticipate import warm, identity, intent
    if config(engine.path).get("intelligence"):
        primary_cache = engine.last_cache
        warm(engine,result)
        engine.last_cache = primary_cache
    with closing(connect(engine.path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg=config(engine.path)
        st=require_fresh(db,cfg)
        if st["snapshot"]!=result["snapshot"]:
            raise ValueError("Index changed during delivery")
        protected="access_file" in cfg or remote(cfg)
        binding=digest([cfg,query,scope or {},budget,result["route"],st["writer"] if protected else None])
        now=time.time()
        prior=db.execute("SELECT data FROM receipts WHERE id=? AND binding=? AND expires>?",
                         (since,binding,now)).fetchone()
        current=pack(result)
        if cfg.get("intelligence") and result["route"]!="exact":
            from datetime import date
            current.update(task=intent(result,query,scope or {}),day=date.today().isoformat(),
                           items=[identity(r) for r in result.get("evidence",[]) if r["kind"] in ("symbol","test")])
        handle=secrets.token_hex(16)
        full=dict(result,receipt=handle,delivery="full")
        output=full
        if prior:
            delta=difference(result,json.loads(prior[0]),current,since)
            delta["receipt"]=handle
            if count(canonical(delta),cfg)<count(canonical(full),cfg):
                output=delta
            elif delta.get("repeated"):
                output=dict(full,repeated=True,hint="Unchanged. Reuse prior evidence.")
        encoded=canonical(output)
        if count(encoded,cfg)>budget:
            encoded=canonical(result)
        else:
            db.execute("INSERT INTO receipts VALUES(?,?,?,?)",
                       (handle,binding,canonical(current),min(st["expires"],now+900)))
            db.execute("""DELETE FROM receipts WHERE expires<=? OR id IN
                       (SELECT id FROM receipts ORDER BY rowid DESC LIMIT -1 OFFSET 256)""",(now,))
        require_fresh(db,config(engine.path))
        db.commit()
        return encoded
