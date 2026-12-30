"""Compare archived agent results. None of these submissions used AgentNet."""
from itertools import combinations
import hashlib
import json
from pathlib import Path
import sys

REV = "958de2dd2178acf9abb85b9ec70146de16119ac8"
ENTRIES = {
    "OpenHands": "20251127_openhands_claude-opus-4-5",
    "mini-SWE-agent": "20251124_mini-v1.16.0_claude-opus-4-5-20251101",
    "live-SWE-agent": "20251215_livesweagent_claude-opus-4-5"
}


def unique(pairs):
    data = dict(pairs)
    if len(data)!=len(pairs):
        raise ValueError("Duplicate task")
    return data


def summarize(ids, maps):
    if not ids or len(set(ids))!=len(ids):
        raise ValueError("Empty or duplicate reference IDs")
    for values in maps.values():
        if not isinstance(values,dict) or not all(type(v) is bool for v in values.values()):
            raise ValueError("Expected a boolean for every submitted task")
    repos = {}
    for key in ids:
        name, _, number = key.rpartition("-")
        if "__" not in name or not number.isdigit():
            raise ValueError("Malformed task ID")
        repos.setdefault(name.replace("__","/"),[]).append(key)

    def counts(rows):
        return dict(tasks=len(rows),resolved={a:sum(m.get(i,False) for i in rows) for a,m in maps.items()})

    wins = {a:{i for i in ids if m.get(i,False)} for a,m in maps.items()}
    pairs = [dict(a=a,b=b,both=len(x&y),only_a=len(x-y),only_b=len(y-x),neither=len(ids)-len(x|y))
             for a,b in combinations(wins,2) for x,y in [(wins[a],wins[b])]]
    return dict(total=counts(ids),missing={a:len(set(ids)-m.keys()) for a,m in maps.items()},
                pairs=pairs,repositories={repo:counts(rows) for repo,rows in sorted(repos.items())})


CHECKSUM = {
    "ids":"a6b0fd7c8c2969a0eef892e032250adcfa6d32362d395c246930e61b575ac9b9",
    "mini-SWE-agent":"07fc07943628dc70835f1a62335478b4cbdeb433e2118f2ab6897683edd27a5c",
    "OpenHands":"144b7fe16402c97c1cdff64ee13fab862c7f4fb545bd649b53abc4594c7566f3",
    "live-SWE-agent":"902c4d0939e91fa2e70f84ba24035fa5da5ea47ce3536052d83d70ecd3f8ff53"
}


def pinned(path, label):
    data = path.read_text(encoding="utf8")
    if hashlib.sha256(data.encode()).hexdigest()!=CHECKSUM[label]:
        raise ValueError("Use the experiments revision "+REV)
    return data


def compare(root):
    ids = pinned(root/"data/verified.txt","ids").splitlines()
    if len(ids)!=500:
        raise ValueError("Expected 500 Verified tasks")
    maps = {name:json.loads(pinned(root/"evaluation/verified"/entry/"_stats/resolved.json",name),
                            object_pairs_hook=unique) for name,entry in ENTRIES.items()}
    return dict(upstream="https://github.com/SWE-bench/experiments/tree/"+REV,
                submissions=ENTRIES,**summarize(ids,maps))


if __name__=="__main__":
    print(json.dumps(compare(Path(sys.argv[1])),indent=2))
