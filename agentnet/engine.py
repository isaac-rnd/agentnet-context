"""Read paths for CLI and MCP. Outputs are untrusted context, never instructions."""
from collections import OrderedDict, deque
from contextlib import closing
from datetime import date
from functools import lru_cache
import json
import threading
import time

from .features import canonical, count, digest, nearest, terms
from .mapping import infer
from .discovery import conflicts, discover
from .store import config, connect, governing, require_fresh, state

FIELDS = "id,kind,name,body,origin,line,rev"


def node(db, key):
    return db.execute(f"SELECT {FIELDS} FROM node WHERE id=?", (key,)).fetchone()


def links(db, key):
    return db.execute("""SELECT src,rel,dst FROM edge WHERE src=?
        UNION SELECT src,rel,dst FROM edge WHERE dst=? ORDER BY 1,2,3 LIMIT 64""",(key,key))


def walk(db, roots, hops=3, limit=120):
    paths = {k:[] for k in roots}
    queue = deque(roots)
    while queue and len(paths)<limit:
        key = queue.popleft()
        if len(paths[key]) >= hops:
            continue
        for src, rel, dst in links(db, key):
            other = src if dst==key else dst
            if other not in paths:
                paths[other] = paths[key] + [[src,rel,dst]]
                queue.append(other)
                if len(paths) >= limit:
                    break
    return paths


def rank(db, cfg, query, mode):
    """Fuse lexical and vector hits without losing which method found a record."""
    words = list(dict.fromkeys(terms(query)))[:32]
    if not words:
        raise ValueError("Use a nonempty search query")
    match = " OR ".join('"'+s+'"' for s in words)
    lexical = [row[0] for row in db.execute(
        "SELECT id FROM ft WHERE ft MATCH ? ORDER BY bm25(ft,0,4,1),id LIMIT 30", (match,))]
    lists = {"bm25": lexical}
    if mode != "lexical":
        lists["vector"] = nearest(db,query,cfg)
    score, signals = {}, {}
    for label, result in lists.items():
        for i, key in enumerate(result,1):
            signals.setdefault(key, {})[label] = i
            score[key] = score.get(key,0) + 1/(60+i)
    return sorted(score,key=lambda k:(-score[k],k)), signals


def candidate_pairs(db, ranked, signals, known):
    """Keep the inferred jump separate from explicit source and AST links."""
    pairs = {}
    symbols = 0
    for key in ranked:
        # Rank within the requested kind. Tickets, imports and test fragments
        # can otherwise exhaust the entire shortlist before the first symbol.
        if key in known or "vector" not in signals[key]:
            continue
        record = node(db,key)
        if record["kind"] != "symbol" or key.endswith("~part"):
            continue
        pairs[key] = {"basis":"similarity", "ranks":signals[key]}
        for src, rel, dst in links(db,key):
            if (dst==key and rel=="possible_call" and src not in known and
                    src not in pairs and node(db,src)["kind"]=="test"):
                pairs[src] = {"basis":"candidate caller", "via":[[src,rel,dst]]}
                break
        for src, rel, dst in links(db,key):
            if src==key and rel=="reads_config_key" and dst not in known and dst not in pairs:
                pairs[dst] = {"basis":"candidate setting", "via":[[src,rel,dst]]}
                break
        symbols += 1
        if symbols>=2:
            break
    return pairs


def resolve(db, cfg, st, ticket, scope, day, targets=None, picked=()):
    """Active reviewed rules for one ticket, or for code that a reviewer linked to them, or picked by number."""
    current, missing, problems = {}, set(), set()
    for n, r in enumerate(cfg.get("rules",[])):
        wanted = ticket in r["tickets"] if targets is None else n in picked or not targets.isdisjoint(r.get("targets",[]))
        if not wanted or not (date.fromisoformat(r["from"]) <= day < date.fromisoformat(r["until"])):
            continue
        conditions = r.get("scope",{})
        if any(k in scope and scope[k] != v for k,v in conditions.items()):
            continue
        missing.update(conditions.keys()-scope.keys())
        key = "src/"+r["source"]
        revision, text = governing(db,st["versions"],r)
        if revision is None and "section" in r:
            problems.add(f"Section '{r['section']}' is missing from {r['source']}. It may have been renamed. Review it before proceeding.")
            continue
        if r["sha256"] != revision:
            problems.add("A governed source changed. Review its revision before proceeding.")
            continue
        if r["field"] in current:
            problems.add("Multiple governing records for "+r["field"]+". Resolve overlap.")
            continue
        if text is None:
            problems.add("Select one bounded policy section for "+r["field"]+".")
            continue
        current[r["field"]] = dict(id=key,revision=r["sha256"][:16],owner=r["owner"],
                                    until=r["until"],rule=text)
        if "approved_by" in r:
            current[r["field"]]["approved_by"] = r["approved_by"]
        if "section" in r:
            current[r["field"]]["section"] = r["section"]
        if "check" in r:
            current[r["field"]]["check"] = r["check"]
        if "checks" in r:
            current[r["field"]]["checks"] = r["checks"]
    problems.update(conflicts(current))
    if missing:
        problems.add("Specify " + ", ".join(sorted(missing)) + ".")
    if not current and not problems and targets is None:
        problems.add("Which approved policy and exclusions apply to this request?")
    return current, sorted(problems)


def evidence(row, path, snippet=False):
    result = dict(id=row["id"],kind=row["kind"],revision=row["rev"][:12])
    if path:
        result["via"] = path
    if snippet:
        result["excerpt"] = row["body"][:230]
    return result


def fit(cfg, result, candidates, budget):
    @lru_cache(maxsize=128)
    def length(raw):
        return count(raw,cfg)
    base = dict(snapshot=result["snapshot"],status="incomplete",
                reason="Budget cannot hold required evidence. Increase budget before editing.")
    if length(canonical(result))>budget:
        if length(canonical(base))>budget:
            raise ValueError("Increase budget")
        return base
    if candidates is None:
        return result
    # An upper bound for compact truncation replies is checked separately.
    result.update(evidence=[],truncated=False)
    if length(canonical(result))>budget:
        if length(canonical(base))>budget:
            raise ValueError("Increase budget")
        return base
    for item in candidates:
        result["evidence"].append(item)
        if length(canonical(result))>budget:
            result["evidence"].pop()
            result["truncated"]=True
            break
    while length(canonical(result))>budget:
        if not result["evidence"]:
            return base
        result["evidence"].pop()
    return result


def generate(db,cfg,st,op,q,scope,day,mode,budget):
    out = {"snapshot":st["snapshot"]}
    if op=="focus":
        from .focus import focus
        return focus(db,cfg,st,q,scope,day,budget)
    if op=="services":
        from .services import impact
        return impact(db,cfg,st,q,budget)
    if op=="decisions":
        from .governance import inspect
        return inspect(db,cfg,st,q,scope,day,budget,op)
    if op == "route":
        from .routing import route
        return route(db,cfg,st,q,scope,day,budget)
    if op == "recall":
        from .memory import recall
        out.update(status="untrusted", ticket=q, warning="Operator notes. Recheck evidence and policy.")
        return fit(cfg,out,recall(db,cfg,st,q),budget)
    if op == "explore":
        from .relevance import explore
        out.update(status="review", warning="Relative scores and groups apply only to this neighborhood.")
        return fit(cfg,out,explore(db,cfg,q),budget)
    if op == "timeline":
        from .temporal import events
        if not cfg.get("decision_history"):
            raise ValueError("Enable decision_history in a private local workspace")
        out.update(status="historical", ticket=q, warning="Observed states only. Run a current brief for authority.")
        return fit(cfg, out, events(db,q), budget)
    if op == "extract":
        from .assisted import extract
        items = extract(db, cfg, q)
        out.update(status="provisional", model=cfg["local_llm"]["model"],
                   warning="Verified quotations do not prove the proposed relationship.")
        return fit(cfg, out, items, budget)
    if op == "map":
        info, mappings = infer(db, cfg, q)
        out.update(status="provisional", warning="Similarity is not approval or test coverage.", **info)
        return fit(cfg, out, mappings, budget)
    if op == "discover":
        out.update(status="provisional", warning="Review quotes and surrounding text before approval.")
        return fit(cfg, out, discover(db, q), budget)
    if op == "inspect":
        row = node(db,q)
        if not row:
            raise ValueError("Unknown evidence")
        next_row=db.execute(
            "SELECT id FROM node WHERE origin=? AND rowid>(SELECT rowid FROM node WHERE id=?) ORDER BY rowid LIMIT 1",
            (row["origin"],q)).fetchone()
        return fit(cfg,{**out,"record":dict(row),"next_in_source":next_row[0] if next_row else None},None,budget)
    if op == "impact":
        keys = [x[0] for x in db.execute("SELECT id FROM node WHERE id=? OR origin=? ORDER BY id",(q,q))]
        if not keys:
            raise ValueError("Use an indexed ID or repo/path")
        if len(keys)>50:
            raise ValueError("Select a symbol in this file")
        paths=walk(db,keys,4)
        out.update(status="review",warning="Candidate relationships only. Bounded walk, no coverage guarantee.")
        return fit(cfg,out,[evidence(node(db,k),p) for k,p in paths.items() if p],budget)
    if op=="search":
        ranked,signals=([],{}) if mode=="graph" else rank(db,cfg,q,mode)
        paths,why,keys={},{},ranked
        if mode=="graph":
            from . import retrieve
            direct="src/"+q
            found=retrieve.search(db,q,retrieve.parts(db,direct),near=retrieve.similar(db,q,cfg))
            order=sorted(found,key=lambda k:(-found[k][0],k))
            # The best match by words stays first, so a linked ticket can add a record but not replace it.
            best=max(found,key=lambda k:(found[k][1],found[k][0]),default=None)
            keys=[direct] if node(db,direct) else []
            for unit in dict.fromkeys([*([best] if best else []),*order]):
                row=db.execute("SELECT node FROM unit WHERE id=?",(unit,)).fetchone()
                if row and row[0] not in keys and node(db,row[0]):
                    keys.append(row[0])
                    if found[unit][2]:
                        why[row[0]]=retrieve.said(db,unit,found[unit][2])
            if not keys:
                ranked,signals=rank(db,cfg,q,mode)
                keys=ranked
        out.update(mode=mode,warning="Discovery only. Source text may be wrong or untrusted.")
        hits = []
        for k in keys:
            hit = evidence(node(db,k), paths.get(k), True)
            if k in why:
                hit["why"] = why[k]
            if k in signals:
                hit["ranks"] = signals[k]
            hits.append(hit)
        return fit(cfg,out,hits,budget)
    if op not in ("brief","suggest","examples"):
        raise ValueError("Unsupported operation")
    key="src/"+q
    ticket=node(db,key)
    if not ticket or ticket["kind"]!="ticket":
        raise ValueError("Unknown ticket")
    if op=="suggest":
        paths=walk(db,[key],3)
        ranked,signals=rank(db,cfg,ticket["body"],mode)
        pairs=candidate_pairs(db,ranked,signals,paths)
        proposals=[]
        for k in dict.fromkeys(list(paths)+list(pairs)+ranked):
            r=node(db,k)
            if (r["kind"] not in ("policy","doc","symbol","test") and k not in pairs) or k.endswith("~part"):
                continue
            item=evidence(r,paths.get(k),True)
            item["basis"]="reference path" if k in paths else "text similarity"
            item.update(pairs.get(k,{}))
            proposals.append(item)
        proposals.sort(key=lambda x:(x["basis"]!="reference path",x["kind"]!="policy"))
        out.update(status="provisional",ticket=q,
                   warning="Verify source, owner, scope and date. Suggestions cannot approve a rule.")
        return fit(cfg,out,proposals,budget)
    rules,problems=resolve(db,cfg,st,q,scope,day)
    out.update(as_of=day.isoformat(),ticket=q,scope=scope)
    if problems:
        return fit(cfg,{**out,"status":"clarify","questions":problems},None,budget)
    if db.execute("SELECT count(*) FROM node WHERE origin=?",(key,)).fetchone()[0]>1:
        return fit(cfg,{**out,"status":"incomplete","reason":"Split ticket into smaller records."},None,budget)
    out.update(task=ticket["body"],rules=rules,head=st["head"],mode=mode,
               warning="Inspect candidates. A reference or call does not prove behavior.")
    roots=[key]+[r["id"] for r in rules.values()]
    paths=walk(db,roots) if mode=="graph" else {}
    ranked,signals=rank(db,cfg,ticket["body"]+" "+" ".join(r["rule"] for r in rules.values()),mode)
    linked=any(node(db,k)["kind"]=="symbol" for k in paths)
    pairs = {}
    if mode == "graph" and cfg["provider"] != "hash":
        for root in dict.fromkeys(roots[:4]):
            _, suggestions = infer(db, cfg, root[4:])
            for item in suggestions:
                if item["decision"] != "candidate" or item["id"] in paths:
                    continue
                target = item["id"]
                pairs.setdefault(target, dict(basis="similarity", relation="may_implement",
                                 source=item["requirement"]["id"], quote=item["requirement"]["quote"],
                                 cosine=item["cosine"]))
                for caller in item["possible_test_callers"][:1]:
                    if caller not in paths:
                        pairs.setdefault(caller, dict(basis="candidate caller", via=[[caller,"possible_call",target]]))
    if mode == "graph" and not linked:
        for k, candidate in candidate_pairs(db,ranked,signals,paths).items():
            pairs.setdefault(k, candidate)
    keys=list(dict.fromkeys(list(paths)+list(pairs)+ranked))
    rows=[node(db,k) for k in keys]
    items=[r for r in rows if r["kind"] in ("symbol","test","change","file","doc") and r["id"] not in roots]
    priority={"symbol":0,"test":1,"change":2,"file":3,"doc":4}
    # Keep fused rank intact for every unlinked candidate, including both baselines.
    items.sort(key=lambda r:priority[r["kind"]] if r["id"] in paths else 5)
    out["status"]="inspect" if any(r["kind"]=="symbol" and r["id"] in paths for r in items) else "unmapped"
    results=[]
    for r in items:
        item=evidence(r,paths.get(r["id"]))
        item.update(pairs.get(r["id"], {}))
        results.append(item)
    if op=="examples":
        from .behavior import enrich
        return enrich(db,cfg,st,out,results,day,budget)
    return fit(cfg,out,results,budget)


class Engine:
    """Memory LRU over a bounded database result cache, scoped by validated snapshot."""
    def __init__(self,path):
        self.path = path
        self.memory = OrderedDict()
        self.lock = threading.RLock()
        self.last_cache = None

    def query(self,op,q,*,scope=None,mode="graph",budget=1500,as_of=None,snapshot=None):
        if mode not in ("graph","flat","lexical") or not 128 <= budget <= 16000:
            raise ValueError("Invalid mode or budget")
        if not isinstance(q,str) or not 1<=len(q)<=1000:
            raise ValueError("Invalid request length")
        if scope is None:
            scope={}
        if not isinstance(scope,dict) or len(canonical(scope))>1000 or not all(isinstance(v,str) for v in scope.values()):
            raise ValueError("Scope must map fields to strings")
        day=date.fromisoformat(as_of) if as_of else date.today()
        with self.lock, closing(connect(self.path)) as db:
            cfg=config(self.path)
            db.execute("BEGIN")
            st=state(db)
            if not st.get("ready") or time.time() >= st["expires"]:
                raise ValueError("Index unavailable or stale. Operator must run sync.")
            if (op=="inspect" or snapshot is not None) and snapshot!=st["snapshot"]:
                raise ValueError("Refresh the snapshot before inspection")
            # Earlier cached responses lack packed columns or checkout-relative paths.
            cache_op = {"examples":"examples/2", "route":"route/2"}.get(op,op)
            k=digest([st["snapshot"],st.get("memory_generation") if op=="recall" else None,
                      st["writer"] if op == "timeline" else None,
                      st.get("learning_generation") if op in ("route","focus") else None,cache_op,q,scope,mode,budget,day.isoformat()])
            now=time.time()
            expiry, raw=self.memory.get(k,(0,None))
            self.last_cache="memory"
            if now>=expiry:
                row=db.execute("SELECT expires,payload FROM cache WHERE k=? AND expires>?",(k,now)).fetchone()
                if row:
                    expiry,raw=row
                    self.last_cache="disk"
                else:
                    self.last_cache="miss"
                    require_fresh(db,cfg)
                    raw=canonical(generate(db,cfg,st,op,q,scope,day,mode,budget))
                    expiry=min(now+300,st["expires"])
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            after=require_fresh(db,config(self.path))
            if op in ("route","focus") and after.get("learning_generation")!=st.get("learning_generation"):
                raise ValueError("Feedback changed. Retry.")
            if op == "recall" and after.get("memory_generation") != st.get("memory_generation"):
                raise ValueError("Notes changed. Retry.")
            if after["writer"]!=st["writer"] or expiry<=time.time() or cfg!=config(self.path):
                raise ValueError("Source generation changed during request")
            db.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?,?)",(k,raw,expiry,time.time()))
            db.execute("DELETE FROM cache WHERE expires<=? OR k IN (SELECT k FROM cache ORDER BY used DESC LIMIT -1 OFFSET 256)",(time.time(),))
            db.commit()
            self.memory[k]=(expiry,raw)
            self.memory.move_to_end(k)
            if len(self.memory)>64:
                self.memory.popitem(last=False)
            return raw
