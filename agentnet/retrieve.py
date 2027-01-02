"""Rank records by their words, then by what they are connected to. The strongest single link is kept as the reason."""
from collections import defaultdict
import json
import re

from . import documents
from .features import COMMON, nearest, terms, written
from .links import MARKED, files_named, mentioned, reason

TOP, DAMPING, POWER = 60, .5, 1.5
WEIGHT = {"overrides": .7, "contains": .7, "part_of": .3, "reads_config_key": .5}
# Words of a request that say nothing about its subject.
FILLER = COMMON | set("please make want need like also just would could about some very much really add change fix update remove show give let "
                      "too now here still better good work works working instead way thing things people user users".split())


def units(origin, kind, records, sections, parts):
    """What one file or record adds to the word index: (id, node, kind, name, place, line, body)."""
    path = " ".join(terms(re.sub(r"\.\w+$", "", origin.partition("/")[2])))
    if origin in records or kind == "doc":
        node = origin if origin in records else next((f"{origin}:{line}#{name}" for k, name, line, _ in parts), origin)
        for s in sections:
            title = s["path"].rpartition(" > ")
            yield f"{origin}@{s['ordinal']}", node, kind, title[2], title[0] if origin in records else path+" "+title[0], s["line"], s["body"]
    else:
        for k, name, line, body in parts:
            yield f"{origin}:{line}#{name}", f"{origin}:{line}#{name}", k, name, path, line, body[:20000]


def store(db, origin, rows):
    forget(db, origin)
    for id_, node, kind, name, place, line, body in rows:
        rid = db.execute("INSERT OR REPLACE INTO unit(id,node,origin,kind,name,place,line) VALUES(?,?,?,?,?,?,?)",
                         (id_, node, origin, kind, name, place, line)).lastrowid
        db.execute("INSERT INTO words(rowid,name,place,body) VALUES(?,?,?,?)", (rid, " ".join(terms(name)), " ".join(terms(place)), " ".join(terms(body))))


def forget(db, origin):
    for rid, in db.execute("SELECT rid FROM unit WHERE origin=?", (origin,)).fetchall():
        db.execute("DELETE FROM words WHERE rowid=?", (rid,))
    db.execute("DELETE FROM unit WHERE origin=?", (origin,))


def connect_all(db, python, batch):
    """Store every link between units with its basis. Record links start at the section that holds the reference."""
    db.execute("DELETE FROM link")
    out = {}

    def add(a, rel, b, basis, conf):
        if a and b and a != b and out.get((a, rel, b), ("", 0))[1] < conf:
            out[a, rel, b] = (basis, conf)
    for a, rel, b, basis, conf in python:
        add(a, rel, b, basis, conf)
    for a, rel, b in db.execute("SELECT src,rel,dst FROM edge WHERE rel='possible_call' OR rel LIKE 'possible_event:%' OR rel='reads_config_key'"):
        if ".py:" not in a or rel != "possible_call":
            add(a, rel, b, "source", .8 if rel == "possible_call" else 1)
    functions, owned, first, parents = defaultdict(set), defaultdict(set), {}, {}
    by_file, code_in, whole = defaultdict(set), defaultdict(list), defaultdict(list)
    for id_, origin, kind, name, place in db.execute("SELECT id,origin,kind,name,place FROM unit ORDER BY rid"):
        if kind in ("symbol", "test", "file") and origin.startswith(("repo/", "repo@")):
            (whole if kind == "file" else code_in)[origin].append(id_)
            by_file[origin.rpartition("/")[2]].add(origin)
        if kind == "symbol":
            functions[name].add(id_)
            owned[origin.rpartition("/")[2].rpartition(".")[0], name].add(id_)
        elif kind not in ("test", "file"):
            first.setdefault(origin, id_)
            full = (place + " > " if place else "") + name
            parents[origin, full] = id_
            if origin.startswith("src/") and place:
                add(id_, "part_of", parents.get((origin, place)), "heading", 1)
    for cls, name, id_ in python_methods(db):
        owned[cls, name].add(id_)
    written_down = [*db.execute("SELECT origin,ordinal,path,body FROM section"), *(
        (o, s["ordinal"], s["path"], s["body"]) for o in first if not o.startswith("src/") and o in batch for s in documents.sections(batch[o][0]))]
    for origin, ordinal, path, body in written_down:
        if origin.startswith("src/shared-") and path == "For AgentNet":
            # The data block of a shared rule names code for the check, not for a reader.
            continue
        for word in mentioned(path+"\n"+body):
            head, _, tail = word.rpartition(".")
            found = owned.get((head.rpartition(".")[2], tail), ()) if head else functions.get(tail, ())
            if len(found) == 1:
                add(f"{origin}@{ordinal}", "names", next(iter(found)), "written as code", 1)
        for name in files_named(body):
            # A short name counts only when one file has it. The link goes to the functions of a small file, or to the file itself.
            places = by_file.get(name.rpartition("/")[2], ())
            fit = [p for p in places if ("/"+p.partition("/")[2]).endswith("/"+name.removeprefix("./"))]
            if len(fit) == 1:
                for id_ in code_in[fit[0]] if len(code_in[fit[0]]) <= 6 else whole.get(fit[0], ()):
                    add(f"{origin}@{ordinal}", "names_file", id_, "written as a path", .9)
    bodies = defaultdict(list)
    for origin, ordinal, body in db.execute("SELECT origin,ordinal,body FROM section ORDER BY origin,ordinal"):
        bodies[origin].append((f"{origin}@{ordinal}", body))
    for a, rel, b in db.execute("SELECT src,rel,dst FROM edge WHERE rel IN ('mentions','links_to') AND src LIKE 'src/%' AND dst LIKE 'src/%'").fetchall():
        a, b = re.sub(r"/\d+~part$", "", a), re.sub(r"/\d+~part$", "", b)
        holding = [id_ for id_, body in bodies[a] if b[4:] in body] or [first.get(a)]
        add(holding[0], rel, first.get(b), "written in the text", 1)
    for sha, tickets, data in db.execute("SELECT sha,tickets,data FROM past").fetchall():
        for path, name in json.loads(data):
            now = [r[0] for r in db.execute("SELECT id FROM unit WHERE origin=? AND name=? AND kind IN ('symbol','test') LIMIT 2", ("repo/"+path, name))]
            for ticket in json.loads(tickets):
                if len(now) == 1:
                    add(first.get("src/"+ticket), "changed", now[0], sha[:10], 1)
    db.executemany("INSERT INTO link VALUES(?,?,?,?,?)", [(*k, *v) for k, v in out.items()])


def python_methods(db):
    for origin, data in db.execute("SELECT origin,data FROM outline"):
        for label, cls in (json.loads(data) or {}).get("classes", {}).items():
            for name, (line, _) in cls["methods"].items():
                yield label.rpartition(".")[2], name, f"{origin}:{line}#{name}"


def similar(db, text, cfg):
    """Close matches from a trained encoder. The default hashed vectors add noise here, so they are not used."""
    if cfg["provider"] == "hash":
        return {}
    return {(r[0] if (r := db.execute("SELECT id FROM unit WHERE node=? LIMIT 1", (key,)).fetchone()) else key): .8**(n+1)
            for n, key in enumerate(nearest(db, text, cfg)[:5])}


def parts(db, origin):
    """Every section of one record. A ticket often names the code below its first heading."""
    return [r[0] for r in db.execute("SELECT id FROM unit WHERE origin=?", (origin,))]


def search(db, text, named=(), top=TOP, near=()):
    """Return {unit: (score, words score, link)}. A link is (source unit, relation, target unit, basis)."""
    # The number in KAN-1 and a lone digit in a list say nothing about the subject.
    plain = re.sub(r"\b[A-Z][A-Z0-9_]*-\d+\b", " ", text)
    words = [w for w in dict.fromkeys(terms(plain)) if w not in FILLER and len(w) > 1][:32]
    score = {}
    if words:
        rows = db.execute("SELECT u.id,-bm25(words,10,3,1) FROM words JOIN unit u ON u.rid=words.rowid WHERE words MATCH ? ORDER BY 2 DESC,u.id LIMIT ?",
                          (" OR ".join('"'+w+'"' for w in words), top)).fetchall()
        best = max((r[1] for r in rows), default=0) or 1
        score = {id_: max(0, s/best)**POWER for id_, s in rows}
    for id_ in near:
        score[id_] = max(score.get(id_, 0), near[id_])
    for id_ in named:
        score[id_] = 1
    for word in {g for m in MARKED.finditer(text) for g in m.groups() if g} | {w for w in re.findall(r"[A-Za-z_$][\w$]+", text) if written(w, text)}:
        for id_, in db.execute("SELECT id FROM unit WHERE name=? AND kind IN ('symbol','test') LIMIT 6", (word.rpartition(".")[2],)):
            score[id_] = 1
    total, via, front = dict(score), {}, score
    for _ in range(2):
        gain = {}
        for a, held in front.items():
            near = db.execute("SELECT src,rel,dst,basis,conf FROM link WHERE src=? UNION ALL SELECT src,rel,dst,basis,conf FROM link WHERE dst=? LIMIT 400", (a, a)).fetchall()
            for src, rel, dst, basis, conf in near:
                other = dst if src == a else src
                value = DAMPING*held*WEIGHT.get(rel, 1)*conf/max(1, len(near))**.5
                if value > gain.get(other, (0,))[0]:
                    gain[other] = (value, (src, rel, dst, basis))
        for other, (value, link) in gain.items():
            total[other] = total.get(other, 0)+value
            if value > via.get(other, (0,))[0]:
                via[other] = (value, link)
        front = {k: v[0] for k, v in gain.items()}
    return {k: (v, score.get(k, 0), via.get(k, (0, None))[1]) for k, v in total.items()}


def code(db, found, limit=3, asked=None):
    """The best functions. An unreviewed ticket can add a function but never push out the best direct match, unless it is the ticket that was asked for."""
    rows = [(k, *v) for k, v in found.items() if (r := db.execute("SELECT kind FROM unit WHERE id=?", (k,)).fetchone()) and r[0] == "symbol"]
    rows.sort(key=lambda r: (-r[1], r[0]))
    direct = max((r for r in rows if r[2]), key=lambda r: (r[2], r[1]), default=None)
    if direct and rows[0] is not direct and rows[0][3] and rows[0][3][0].startswith("src/") and not (asked and rows[0][3][0].startswith(asked+"@")):
        rows.remove(direct)
        rows.insert(0, direct)
    return rows[:limit]


def said(db, key, link):
    """One short reason built from fixed words and record IDs. Text from a document never appears here."""
    if not link:
        return "uses the words of the request"
    src, rel, dst, basis = link
    other = dst if src == key else src
    row = db.execute("SELECT origin,kind,name FROM unit WHERE id=?", (other,)).fetchone()
    label = row["origin"][4:] if row and row["origin"].startswith("src/") else row["name"] if row else other
    kind = {"ticket": "ticket", "change": "change", "symbol": "", "test": "test"}.get(row["kind"], "page") if row else ""
    sure = ", suggested: the only method with this name" if basis == "only method with this name" else ""
    return f"{reason(rel, src == key)} {label}{sure}" + (f" ({kind}, not reviewed)" if kind in ("ticket", "change") else f" ({kind})" if kind else "")
