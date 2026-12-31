"""Trace possible effects along typed edges across configured repository roots."""
from collections import defaultdict, deque

from .engine import node, fit


def repo(key):
    return key.partition("/")[0].partition("@")[2] or "main"


def impact(db,cfg,st,key,budget):
    seeds = [r[0] for r in db.execute("""SELECT id FROM node WHERE (id=? OR origin=?)
              AND kind IN ('symbol','test','file') ORDER BY id LIMIT 51""",(key,key))]
    if not seeds or len(seeds)>50 or not key.startswith(("repo/","repo@")):
        raise ValueError("Choose an indexed file or symbol with at most 50 definitions")
    declared = defaultdict(list)
    unresolved = []
    contracts = cfg.get("service_links",[])
    if not isinstance(contracts,list) or len(contracts)>256:
        raise ValueError("Supply at most 256 directed service links")
    for i,link in enumerate(contracts):
        left,right = link["from"],link["to"]
        label = link["contract"]
        if not isinstance(label,str) or not 1<=len(label)<=160 or repo(left)==repo(right):
            raise ValueError("Use a named contract across different repositories")
        # Require the endpoint IDs to resolve and both literal markers to survive edits.
        for key_id,marker in ((left,link["send"]),(right,link["receive"])):
            row = node(db,key_id)
            if (not row or row["kind"]!="symbol" or not isinstance(marker,str)
                    or not marker.strip() or marker not in row["body"]):
                unresolved.append(i)
                break
        else:
            declared[left].append((right,"declared:"+label))
    queue = deque(seeds)
    paths = {s:[] for s in seeds}
    truncated = False
    while queue:
        current = queue.popleft()
        # A change can affect callers, config readers, tests and downstream consumers.
        neighbors = list(db.execute("""SELECT src,rel FROM edge WHERE dst=?
                     AND rel IN ('possible_call','reads_config_key')
                     UNION SELECT dst,rel FROM edge WHERE src=? AND rel LIKE 'possible_event:%'
                     ORDER BY 1,2 LIMIT 65""",(current,current))) + declared[current]
        if len(neighbors)>64:
            truncated = True
        for target,rel in neighbors[:64]:
            if target in paths:
                continue
            if len(paths)>=200 or len(paths[current])>=6:
                truncated = True
                continue
            paths[target] = paths[current]+[[current,rel,target]]
            queue.append(target)
    found = []
    for target,path in paths.items():
        if not path:
            continue
        row = node(db,target)
        found.append(dict(id=target,repository=repo(target),kind=row["kind"],
                          revision=row["rev"][:12],line=row["line"],path=path))
    found.sort(key=lambda r:(r["repository"]==repo(key),len(r["path"]),r["id"]))
    result = dict(snapshot=st["snapshot"],status="review",root=key,repository=repo(key),
                  downstream=sorted({row["repository"] for row in found}-{repo(key)}),
                  incomplete_walk=truncated,unresolved_links=unresolved,
                  warning="Paths follow possible effects, including reverse calls. Verify contracts and runtime wiring.")
    return fit(cfg,result,found,budget)
