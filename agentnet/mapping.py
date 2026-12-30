"""Scored, snapshot-local inferences kept separate from evidence edges."""
from itertools import islice

from .discovery import discover
from .features import quantize, vectors


def score_symbols(db, queries):
    """Keep two nearest distinct symbols per clause in one pass over stored int8 rows."""
    sparse = []
    for vector in queries:
        packed, _, norm = quantize(vector)
        sparse.append((len(packed), norm, [(i, n) for i, n in enumerate(memoryview(packed).cast("b")) if n]))
    best = [[] for _ in queries]
    for key, rev, blob, length in db.execute(
            "SELECT id,rev,vec,norm FROM node WHERE kind='symbol' AND id NOT LIKE '%~part'"):
        v = memoryview(blob).cast("b")
        for ranked, (size, norm, weights) in zip(best, sparse, strict=True):
            if size != len(v):
                raise ValueError("Embedding dimension changed. Sync with a pinned model.")
            if not weights:
                continue
            score = sum(value * v[index] for index, value in weights) / (norm * length)
            ranked.append((score, key, rev))
            ranked.sort(key=lambda row: (-row[0], row[1]))
            del ranked[2:]
    return best


def infer(db, cfg, source):
    clauses = list(islice(discover(db, source), 17))
    if cfg["provider"] == "hash":
        return {"reason": "Choose compact or a local embedding provider to infer semantic links."}, []
    findings = []
    info = {"provider": cfg["provider"], "more_clauses": len(clauses) > 16}
    if not clauses:
        return info, findings
    queries = vectors([c["quote"] for c in clauses[:16]], cfg, query=True)
    for clause, ranked in zip(clauses[:16], score_symbols(db, queries), strict=True):
        item = {"requirement": clause, "decision": "below_threshold"}
        if ranked and ranked[0][0] >= 0.60:
            score, key, rev = ranked[0]
            margin = score - ranked[1][0] if len(ranked) > 1 else None
            if margin is not None and margin < 0.08:
                item.update(decision="ambiguous", alternatives=[r[1] for r in ranked])
            else:
                callers = [r[0] for r in db.execute("""
                    SELECT src FROM edge JOIN node ON src=node.id
                    WHERE dst=? AND rel='possible_call' AND kind='test' ORDER BY src LIMIT 3
                """, (key,))]
                item.update(decision="candidate", id=key, revision=rev[:16],
                            relation="may_implement", possible_test_callers=callers)
            item.update(cosine=round(score, 4), margin=round(margin, 4) if margin is not None else None)
        findings.append(item)
    return info, findings
