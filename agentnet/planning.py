"""Evidence-led onboarding, budgeted task plans and short-lived cross-client handoffs."""
from contextlib import closing
from datetime import date
import json
import re
import secrets
import time

from .discovery import statements
from .engine import fit, node, rank, resolve, walk
from .features import canonical, count, digest, identifier, keywords, terms, written
from .focus import focus
from .governance import locate, rule_checks
from .applies import MEANING, active, describe, fitting
from .retrieve import code, parts, said, search, similar
from .store import config, connect, governed_tickets, require_fresh
from . import collect
from .topology import contracts


def hints(db, words, origins, limit=6):
    records=db.execute("""SELECT id,kind,body,origin,rev FROM node
        WHERE kind IN ('doc','change','symbol','test','file') AND (origin LIKE 'repo%' OR origin LIKE 'git/%')
        ORDER BY CASE kind WHEN 'doc' THEN 0 WHEN 'change' THEN 1 ELSE 2 END,id LIMIT 12000""")
    options=[]
    for key,kind,body,origin,rev in records:
        if kind=="change":
            body=body.splitlines()[0] if body else ""
        for line,quote in statements(body):
            if len(quote)>300:
                continue
            if kind in ("symbol","test","file") and not quote.lstrip().startswith(("#","//","*","'",'"')):
                continue
            score=len(words.intersection(terms(quote)))+3*(origin in origins)
            if words and not score:
                continue
            options.append((score,dict(id=key,segment_line=line,revision=rev[:12],source=kind,quote=quote)))
            if len(options)>=512:
                break
        if len(options)>=512:
            break
    options.sort(key=lambda p:-p[0])
    return [item for _,item in options[:limit]]


def overview(db,st):
    links=list(contracts(db))
    return dict(status="provisional",snapshot=st["snapshot"],reconciliation=st.get("reconciliation",{}),
                candidate_rules=hints(db,set(),set()),contracts=links[:25],total_contracts=len(links),
                warning="Discovery only. Verify subjects, quotes, routes and runtime ownership.")


def budget_for(window,reserve,maximum,exact,governed,interfaces):
    if (not all(type(n) is int for n in (window,reserve,maximum)) or not 256<=maximum<=16000
            or reserve<0 or not 256<=window-reserve<=10000000):
        raise ValueError("Leave at least 256 units available and choose a 256..16000 response cap")
    level="policy" if governed else "distributed" if interfaces else "symbol" if exact else "discovery"
    desired={"symbol":1600,"discovery":2600,"distributed":4200,"policy":5400}[level]
    return dict(complexity=level,limit=min(maximum,desired,window-reserve),window=window,reserve=reserve)


def sources(db,cfg,text,linked):
    """Connected records near this task. Titles and links only, so unreviewed prose is never delivered as policy."""
    if not cfg.get("collections"):
        return []
    near=walk(db,["src/"+linked[0]],2,60) if linked else {}
    ranked,_=rank(db,cfg,text,"graph")
    found={}
    for key in [*near,*ranked]:
        row=node(db,key)
        name=row["origin"][4:]
        if row["origin"].startswith("src/") and name not in linked and name not in found and len(found)<5:
            info=collect.details(db,name)
            if info:
                found[name]=dict(id=row["origin"],kind=row["kind"],**info,**({"linked":True} if key in near else {}))
    return list(found.values())


def unreviewed(db,cfg,found):
    """Pages near this request that may hold a rule nobody has approved. Their wording is not delivered as a rule."""
    done={(r["source"],r.get("section")) for r in cfg.get("rules",[])}
    pages=[]
    for key in sorted((k for k,v in found.items() if k.startswith("src/") and v[1]>=.6),key=lambda k:-found[k][1]):
        origin,_,ordinal=key.rpartition("@")
        row=db.execute("""SELECT s.path FROM section s JOIN fact f ON f.origin=s.origin AND f.ordinal=s.ordinal AND f.kind='rule'
                          WHERE s.origin=? AND s.ordinal=? LIMIT 1""",(origin,int(ordinal))).fetchone()
        if row and (origin[4:],row[0]) not in done and origin[4:] not in pages:
            pages.append(origin[4:])
    return dict(pages=pages[:3],ask="These pages may hold a rule about this that nobody has approved. Ask the user to review them with agentnet app.") if pages else None


def build(db,cfg,st,query,scope,window,reserve,maximum,share=False):
    if (not isinstance(query,str) or not query.strip() or len(query)>1000 or not isinstance(scope,dict)
            or len(canonical(scope))>1000 or not all(isinstance(v,str) for v in scope.values())):
        raise ValueError("Supply a task and a string scope")
    words=set(re.findall(r"[\w]+(?:-[\w]+)*",query))
    tickets=sorted(governed_tickets(cfg) & words)
    linked=sorted(collect.tickets(db,words)) if not tickets else []
    names=list(dict.fromkeys(re.findall(r"[\w$]+",query)))[:30]
    if not names:
        raise ValueError("Use a task with searchable terms")
    exact=[row[0] for row in db.execute("SELECT id FROM node WHERE kind='symbol' AND id NOT LIKE '%~part' AND name IN ("+
          ",".join("?" for _ in names)+") ORDER BY id LIMIT 12",[n for n in names if written(n,query)]+[""]*sum(not written(n,query) for n in names))]
    direct=node(db,query)
    if direct and direct["kind"]=="symbol" and not query.endswith("~part"):
        exact=[query]
    core=dict(snapshot=st["snapshot"],status="provisional")
    if len(tickets or linked)>1:
        size=budget_for(window,reserve,maximum,False,True,False)
        return fit(cfg,dict(core,status="clarify",questions=["Choose one governing ticket."]),None,size["limit"])
    if tickets:
        core=focus(db,cfg,st,tickets[0],scope,date.today(),16000)
        if core["status"] in ("clarify","incomplete"):
            size=budget_for(window,reserve,maximum,False,True,False)
            return fit(cfg,core,None,size["limit"])
        seeds=[p["id"] for p in core.get("evidence",[]) if p["kind"]=="symbol"]
        core["authority"]="Reviewed policy applies within the cited scope. Verify code candidates."
    else:
        day,text=date.today(),query
        if linked:
            record=node(db,"src/"+linked[0])
            text=query+" "+record["body"][:800]
        strong,weak=fitting(db,cfg,text,day)
        every=cfg.get("rules",[])
        governs=lambda keys:{n for n,r in enumerate(every) for k in keys if (row:=node(db,k)) and row["origin"]+"#"+row["name"] in r.get("targets",[])}
        # Code that the request names, then code governed by a rule that fits, then the best matches.
        picked={n for n in strong if active(every[n],day)}|governs(exact)
        governed=[row["id"] for n in sorted(picked) for t in every[n].get("targets",[]) if (row:=locate(db,t))]
        found=search(db,text,parts(db,"src/"+linked[0]) if linked else (),near=similar(db,text,cfg))
        ranked=[r for r in code(db,found,asked="src/"+linked[0] if linked else None) if r[1]>=.05]
        # Code that the request names, then code governed by a rule that fits, then what the words and links lead to.
        seeds=list(dict.fromkeys(exact or [*governed,*(r[0] for r in ranked)]))[:3]
        why={r[0]:said(db,r[0],r[3]) for r in ranked}
        why.update({k:"governed by a rule that matches" for k in governed},**{k:"named in the request" for k in exact})
        rules,problems=resolve(db,cfg,st,None,scope,day,set(),picked)
        core["authority"]="No approved rule matches this request."
        if linked:
            core["authority"]="No reviewed rule governs this ticket. Confirm expected behavior with its owner before editing."
            core["linked_ticket"]=dict(id=linked[0],**collect.details(db,linked[0]),excerpt=record["body"][:900],
                                       clipped=len(record["body"])>900 or bool(node(db,record["id"]+"/1~part")),reviewed=False)
        if seeds:
            core["why"]={k:why[k] for k in seeds}
        related_sources=sources(db,cfg,text,linked)
        if related_sources:
            core["related_sources"]=related_sources
        waiting=unreviewed(db,cfg,found)
        if waiting:
            core["unreviewed"]=waiting
        if problems:
            size=budget_for(window,reserve,maximum,False,True,False)
            return fit(cfg,dict(core,status="clarify",questions=problems),None,size["limit"])
        if rules:
            for n in strong.keys()&picked:
                if every[n]["field"] in rules:
                    rules[every[n]["field"]]["matched_on"]=strong[n]
            checks=list(rule_checks(db,rules,cfg))
            core.update(status="inspect",rules=rules,authority="Each rule says why it was matched. Follow it if the request is about that. Verify other candidates.",
                        **({"checks":checks} if checks else {}))
        held=[n for n in [*strong,*weak,*sorted(governs(seeds[:3]))] if n not in picked]
        possible=describe(db,cfg,st,dict.fromkeys(held),day,{**weak,**strong})
        if possible:
            core["possible_rules"]=dict(meaning=MEANING,rules=possible)
        named={every[n]["field"] for n in picked}|{p["name"] for p in possible}
        others=[r["field"] for r in every if r["field"] not in named]
        if others:
            core["other_rules"]=others[:12]
            if len(others)>12:
                core["more_rules"]=len(others)-12
        if len(exact)>1 and len({node(db,k)["name"] for k in exact})==1:
            core.update(status="clarify",questions=["Select the intended symbol or refine the task."],matches=exact)
        if not seeds and not rules and not linked and not any(identifier(n) for n in names):
            # Nothing here belongs to this request, so the reply stays short.
            size=budget_for(window,reserve,maximum,False,False,False)
            return fit(cfg,dict(core,status="unmatched",authority="No approved rule or code matches this request. Work as usual, and ask again with the name of a rule if one is relevant."),None,size["limit"])
    paths=walk(db,seeds[:3],2,60) if seeds else {}
    origins={node(db,k)["origin"] for k in seeds}
    related=[]
    groups=list(contracts(db))
    seen=set()
    affected=set(origins)
    for hop in (1,2):
        frontier=set(affected)
        for i,group in enumerate(groups):
            if i in seen or not any(p["file"] in frontier for p in group["points"]):
                continue
            seen.add(i)
            related.append(dict(group,hop=hop))
            if group["state"]=="candidate":
                affected.update(p["file"] for p in group["points"])
    if affected-origins:
        core["affected_files"]=sorted(affected-origins)[:12]
        core["additional_files"]=max(0,len(affected-origins)-12)
    if st.get("reconciliation",{}).get("truncated"):
        core["incomplete_topology"]=True
    sizing=budget_for(window,reserve,maximum,bool(exact),bool(tickets or core.get("rules")),bool(related))
    limit=max(128,sizing["limit"]-(120 if share else 0))
    tests=[key for key in paths if not key.endswith("~part") and node(db,key)["kind"]=="test"]
    for origin in sorted(affected-origins)[:12]:
        tests.extend(row[0] for row in db.execute(
            """SELECT DISTINCT t.id FROM edge e JOIN node n ON e.dst=n.id JOIN node t ON t.id=e.src
               WHERE n.origin=? AND t.kind='test' AND e.rel='possible_call' ORDER BY t.id LIMIT 5""",(origin,)))
    tests=list(dict.fromkeys(tests))
    core.update(budget=sizing,implementation=seeds[:3],tests=tests[:5],contracts_found=len(related),
                warning="Candidates are untrusted. Verify scope, run the relevant tests and keep normal CI.")
    if not seeds and not tickets and not core.get("rules"):
        core.update(status="clarify",questions=["Which tracked symbol or ticket should anchor this change?"])
    core["steps"]=["Review the cited policy and exclusions." if tickets else "Confirm expected outcomes with the owner.",
                   "Inspect the implementation and verify linked consumers." if related else "Check the implementation boundary.",
                   "Run the listed tests and add a boundary example." if tests else "Locate or add a regression test before editing."]
    candidates=[]
    if not tickets:
        for key in seeds[:2]:
            r=node(db,key)
            candidates.append(dict(kind="symbol",id=key,line=r["line"],revision=r["rev"][:12],
                                   excerpt=r["body"][:750],clipped=len(r["body"])>750 or bool(node(db,key+"/1~part"))))
    candidates.extend(dict(kind="contract",link=g) for g in related[:10])
    candidates.extend(dict(kind="candidate_rule",**h) for h in hints(db,set(terms(query)),origins,4))
    for key in tests[:2]:
        r=node(db,key)
        candidates.append(dict(kind="test",id=key,revision=r["rev"][:12],excerpt=r["body"][:320]))
    # Required evidence is never trimmed. Skip an oversized optional row rather than losing later ones.
    core.update(context=[],omitted=len(candidates)+max(0,len(related)-10))
    if count(canonical(core),cfg)>limit:
        return fit(cfg,core,None,limit)
    for row in candidates:
        trial=dict(core,context=core["context"]+[row],omitted=core["omitted"]-1)
        if count(canonical(trial),cfg)<=limit:
            core=trial
    return core


def request(path,query=None,scope=None,window=16000,reserve=4000,maximum=5400,share=False,handle=None):
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg=config(path)
        st=require_fresh(db,cfg)
        now=time.time()
        db.execute("DELETE FROM handoff WHERE expires<=?",(now,))
        if handle is not None:
            if not re.fullmatch(r"[0-9a-f]{32}",handle):
                raise ValueError("Expected an opaque handoff ID")
            row=db.execute("SELECT payload FROM handoff WHERE key=? AND snapshot=? AND day=? AND expires>?",
                           (digest(handle),st["snapshot"],date.today().isoformat(),now)).fetchone()
            if not row:
                raise ValueError("Handoff expired or invalidated. Create a new plan.")
            result=json.loads(row[0])
        elif query is None:
            result=overview(db,st)
        else:
            result=build(db,cfg,st,query,scope if scope is not None else {},window,reserve,maximum,share)
            if share and result["status"] not in ("incomplete","clarify","unmatched"):
                receipt=secrets.token_hex(16)
                expires=min(st["expires"],now+900)
                packet=dict(result,handoff=receipt,expires=int(expires))
                if count(canonical(packet),cfg)>result["budget"]["limit"]:
                    raise ValueError("Leave room in the budget for a handoff receipt")
                db.execute("INSERT INTO handoff VALUES(?,?,?,?,?)",
                           (digest(receipt),st["snapshot"],date.today().isoformat(),expires,canonical(result)))
                db.execute("DELETE FROM handoff WHERE rowid IN (SELECT rowid FROM handoff ORDER BY rowid DESC LIMIT -1 OFFSET 32)")
                result=packet
        require_fresh(db,config(path))
        if handle is not None and not db.execute("SELECT 1 FROM handoff WHERE key=? AND day=? AND expires>?",
                (digest(handle),date.today().isoformat(),time.time())).fetchone():
            raise ValueError("Plan expired during delivery")
        db.commit()
        return result
