"""Explain a bounded neighborhood with weighted PageRank and label propagation."""
from collections import defaultdict

WEIGHT = {"possible_call": 3.0, "reads_config_key": 2.0, "part_of": 0.5,
          "changed_file_containing": 0.8, "mentions": 1.5}


def analyze(db, seeds, limit=120):
    from .engine import links, walk
    paths = walk(db, seeds, hops=4, limit=limit)
    graph = {k: defaultdict(float) for k in sorted(paths)}
    edges = set()
    for key in graph:
        for a, rel, b in links(db, key):
            if a in graph and b in graph and a != b and (a,rel,b) not in edges:
                edges.add((a,rel,b))
                weight = 2.5 if rel.startswith("possible_event:") else WEIGHT.get(rel,1.0)
                graph[a][b] += weight
                graph[b][a] += weight
    labels = {k:k for k in graph}
    for _ in range(12):
        moved = False
        for k, nbrs in graph.items():
            if not nbrs:
                continue
            votes = defaultdict(float)
            for other, weight in nbrs.items():
                votes[labels[other]] += weight
            best = min(votes, key=lambda x:(-votes[x], x))
            if votes[best] > votes.get(labels[k],0):
                labels[k] = best
                moved = True
        if not moved:
            break
    groups = {v:i+1 for i,v in enumerate(sorted(set(labels.values())))}
    total = sum(seeds.values())
    restart = {k:seeds.get(k,0)/total for k in graph}
    score = restart.copy()
    degree = {k:sum(n.values()) for k,n in graph.items()}
    for _ in range(40):
        dangling = sum(score[k] for k in graph if not degree[k])
        new = {k:(0.15+0.85*dangling)*restart[k] for k in graph}
        for k, nbrs in graph.items():
            for other, weight in nbrs.items():
                new[other] += 0.85 * score[k] * weight / degree[k]
        delta = sum(abs(score[k]-new[k]) for k in graph)
        score = new
        if delta < 1e-8:
            break
    rows = [dict(id=k, score=round(score[k],8), community=groups[labels[k]],
                 hops=len(paths[k]), via=paths[k]) for k in sorted(graph,key=lambda k:(-score[k],k))]
    return rows, sorted(edges)


def explore(db,cfg,query):
    from .engine import node, rank
    direct = next((key for key in (query,"src/"+query) if node(db,key)), None)
    signals = {}
    if direct:
        seeds = {direct:1.0}
    else:
        ranked, signals = rank(db,cfg,query,"graph")
        seeds = {k:1/i for i,k in enumerate(ranked[:4],1)}
    if not seeds:
        return []
    rows, _ = analyze(db,seeds)
    for r in rows:
        item = node(db,r["id"])
        r.update(kind=item["kind"], revision=item["rev"][:12], excerpt=item["body"][:160])
        if r["id"] in signals:
            r["ranks"] = signals[r["id"]]
    return rows
