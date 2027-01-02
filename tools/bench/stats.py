"""Paired comparison by task. Cost counts every attempt, and only accepted changes divide it."""
import math
import random


def rate(rows):
    won = sum(a for _, a in rows)
    return sum(c for c, _ in rows)/won if won else math.inf


def ratio(tasks, arm, control):
    a, n = (rate([x for t in tasks for x in t[k]]) for k in (arm, control))
    return a/n if 0 < n < math.inf else math.nan


def gain(tasks, arm, control):
    f = lambda k: sum(a for t in tasks for _, a in t[k])/max(1, sum(len(t[k]) for t in tasks))
    return f(arm)-f(control)


def interval(groups, work, draws=10000, seed=7):
    """Draw whole tasks again within each family, so that repeats of one task stay together."""
    r, out = random.Random(seed), []
    for _ in range(draws):
        value = work([r.choice(g) for g in groups for _ in g])
        out.append(math.inf if math.isnan(value) else value)
    out.sort()
    return out[int(.025*draws)], out[int(.975*draws)-1]
