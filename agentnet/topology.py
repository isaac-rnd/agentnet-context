"""Reconcile inferred contract endpoints only inside the fresh, authorized index."""
from collections import defaultdict
from pathlib import PurePosixPath
import re


PATH = r"(/[a-zA-Z0-9_./{}:-]{0,118})"
HTTP = re.compile(r"""\b([\w.]+)\.(get|post|put|patch|delete)\(\s*['"]"""+PATH+r"""['"]""", re.I)
SPRING = re.compile(r"""@(Get|Post|Put|Patch|Delete)Mapping\(\s*["']"""+PATH+r"""['"]""")
EVENT = re.compile(r"""\b(publish|subscribe|emit|consume)\(\s*['"]([\w-]+(?:[./:][\w-]+)+)['"]""")
SQL = re.compile(r"""\b(insert\s+into|update|delete\s+from|from|join)\s+([a-zA-Z_][.\w]{0,88})\b""",re.I)
COMMENT = re.compile(r"^\s*(?:#|//|/\*|\*|--)")
SUPPORTED = {".py",".js",".ts",".tsx",".java",".go",".rs",".sql"}


def markers(line,sql):
    if COMMENT.match(line):
        return
    for hit in HTTP.finditer(line):
        client,verb,path=hit.groups()
        cname=client.split(".")[-1].lower()
        if cname in ("app","router","server","api","blueprint"):
            yield "http",verb.upper()+" "+path,"serve"
        elif cname in ("http","requests","httpx","client","axios","rest","session"):
            yield "http",verb.upper()+" "+path,"call"
    for verb,path in SPRING.findall(line):
        yield "http",verb.upper()+" "+path,"serve"
    for verb,topic in EVENT.findall(line):
        if len(topic)<=120:
            yield "event",topic,"send" if verb in ("publish","emit") else "receive"
    if sql or re.search(r"\b(?:select\b.*\bfrom|insert\s+into|update\s+[\w.]+\s+set|delete\s+from)\b",line,re.I):
        for action,table in SQL.findall(line):
            yield "table",table.lower(),"read" if action.lower() in ("from","join") else "write"


def detect(batch):
    for origin in sorted(batch):
        ext=PurePosixPath(origin).suffix
        if not origin.startswith(("repo/","repo@")) or ext not in SUPPORTED:
            continue
        source,revision=batch[origin]
        for line_no,line in enumerate(source.splitlines(),1):
            for kind,key,role in markers(line[:2000],ext==".sql"):
                yield kind,key,role,origin,line_no,revision[:12]


def reconcile(db,batch):
    """Replace stale endpoint rows atomically. No guessed renames of human contracts."""
    previous={tuple(row) for row in db.execute("SELECT kind,contract,role,origin,line FROM endpoint")}
    records=set()
    clipped=False
    for entry in detect(batch):
        if len(records)>=10000:
            clipped=True
            break
        records.add(entry)
    current={r[:5] for r in records}
    old,new=previous-current,current-previous
    def groups(rows):
        result=defaultdict(list)
        for r in rows:
            result[r[:3]].append(r)
        return result
    a,b=groups(previous),groups(current)
    moved=sum(len(a[k])==len(b[k])==1 for k in {r[:3] for r in old}&{r[:3] for r in new})
    db.execute("DELETE FROM endpoint")
    db.executemany("INSERT INTO endpoint VALUES(?,?,?,?,?,?)",sorted(records))
    return dict(endpoints=len(current),added=len(new)-moved,retired=len(old)-moved,
                relocated=moved,truncated=clipped)


def contracts(db):
    groups=defaultdict(list)
    for kind,key,role,origin,line,rev in db.execute("SELECT * FROM endpoint ORDER BY kind,contract,role,origin,line"):
        groups[kind,key].append(dict(role=role,file=origin,line=line,revision=rev))
    for (kind,key),points in groups.items():
        roles={p["role"] for p in points}
        yield dict(kind=kind,contract=key,state="candidate" if len(roles)>1 else "unpaired",
                   points=points[:12],omitted=max(0,len(points)-12))
