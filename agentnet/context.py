"""The connected context as a person sees it: a bounded picture, and why each link exists."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date

from . import collect, linking
from .links import reason
from .retrieve import search
from .store import config, connect, governing, state

CODE = ("symbol", "test")


def links(db, cfg, st):
    """Every link as (a, b, words from a, words from b, state, basis). Three states only: approved, found, suggested."""
    today, out, taken = date.today(), [], set()
    now = {f"{r['origin']}#{r['name']}": r["id"] for r in db.execute("SELECT id,origin,name FROM unit WHERE kind='symbol'")}
    sections = {(r["origin"], r["path"]): f"{r['origin']}@{r['ordinal']}" for r in db.execute("SELECT origin,path,ordinal FROM section")}
    for rule in cfg.get("rules", []):
        page = sections.get(("src/"+rule["source"], rule.get("section", ""))) or sections.get(("src/"+rule["source"], ""))
        if governing(db, st["versions"], rule)[0] != rule["sha256"]:
            words = ("has a paused rule for", "has a paused rule from")
        elif not date.fromisoformat(rule["from"]) <= today < date.fromisoformat(rule["until"]):
            words = ("has an expired rule for", "has an expired rule from")
        else:
            words = ("governs", "is governed by")
        for target in rule.get("targets", []):
            if page and target in now:
                taken.add(frozenset((page, now[target])))
                out.append((page, now[target], *words, "approved" if words[0] == "governs" else "paused", ""))
    for src, rel, dst, basis, conf in db.execute("SELECT src,rel,dst,basis,conf FROM link WHERE rel!='part_of' ORDER BY conf DESC,src,dst"):
        pair = frozenset((src, dst))
        if pair not in taken:
            taken.add(pair)
            out.append((src, dst, reason(rel, True), reason(rel, False), "found" if conf >= .7 else "suggested", "" if conf >= .7 else basis))
    return out


def names(db, unit):
    """Title, kind and place of one unit, in words that a person knows."""
    title, place = unit["name"], unit["origin"].partition("/")[2]
    if unit["origin"].startswith("src/"):
        known = collect.details(db, unit["origin"][4:])
        page = known.get("title") or unit["origin"][4:]
        title, place = (unit["name"] or page, page if unit["name"] else known.get("collection") or unit["origin"][4:])
        return dict(title=title, place=place, **({"url": known["url"]} if known.get("url") else {}))
    return dict(title=title or place, place=place)


def picture(path, focus=None, query="", limit=80):
    """Nodes and links for one screen. Connected records first, then the best connected code."""
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg, st = config(path), state(db)
        if not st.get("ready"):
            return dict(total=0, nodes=[], links=[], ready=False)
        rows = {r["id"]: r for r in db.execute("SELECT id,origin,kind,name,place,line FROM unit WHERE kind!='file'")}
        every = [x for x in links(db, cfg, st) if x[0] in rows and x[1] in rows]
        near = defaultdict(set)
        for a, b, *_ in every:
            near[a].add(b)
            near[b].add(a)
        if query and not focus:
            found = search(db, query[:300])
            focus = max((k for k in found if k in rows), key=lambda k: found[k][0], default=None)
        # A page is drawn once, or once for each section that is connected to something.
        drawn = {k for k, r in rows.items() if r["kind"] in CODE or near[k]}
        seen = {rows[k]["origin"] for k in drawn}
        for k, r in rows.items():
            if r["origin"] not in seen:
                seen.add(r["origin"])
                drawn.add(k)
        if focus in rows:
            keep = {focus} | near[focus]
            for k in sorted(near[focus], key=lambda k: -len(near[k])):
                if len(keep) >= limit:
                    break
                keep |= set(sorted(near[k])[:6])
            order = sorted(keep, key=lambda k: (k != focus, k not in near[focus], -len(near[k]), k))
        else:
            weight = lambda k: (bool(near[k]))*(4 if rows[k]["origin"].startswith("src/") else 1)+(1 if rows[k]["origin"].startswith("src/") else 0)+min(len(near[k]), 12)/12
            order = sorted(drawn, key=lambda k: (-weight(k), k))
        kept = order[:limit]
        nodes = [dict(id=k, kind=rows[k]["kind"], line=rows[k]["line"], links=len(near[k]), **names(db, rows[k])) for k in kept]
        count, shown, inside = Counter(), [], set(kept)
        for a, b, _, _, mark, _ in every:
            # At most four lines for each record keep the picture readable. The side panel lists all of them.
            if a in inside and b in inside and (focus in (a, b) or max(count[a], count[b]) < 4):
                count.update((a, b))
                shown.append(dict(a=a, b=b, state=mark))
        return dict(total=len(rows), nodes=nodes, links=shown, focus=focus, ready=True, kinds=Counter(r["kind"] for r in rows.values()), linked=len(every))


def record(path, key):
    """One record with every link and its reason."""
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg, st = config(path), state(db)
        unit = db.execute("SELECT id,origin,kind,name,place,line FROM unit WHERE id=?", (key,)).fetchone()
        if not unit or not st.get("ready"):
            raise ValueError("That record is not in the index")
        if unit["kind"] in CODE:
            text = "\n".join(r[0] for r in db.execute("SELECT body FROM node WHERE id=? OR id LIKE ? ORDER BY rowid LIMIT 2", (key, key.replace("%", "")+"/%~part")))
        else:
            row = db.execute("SELECT body FROM section WHERE origin=? AND ordinal=?", (unit["origin"], int(key.rpartition("@")[2]))).fetchone()
            text = row[0] if row else ""
        rows = []
        for a, b, ahead, back, mark, basis in links(db, cfg, st):
            if key in (a, b):
                other = db.execute("SELECT id,origin,kind,name,place,line FROM unit WHERE id=?", (b if a == key else a,)).fetchone()
                if other:
                    rows.append(dict(id=other["id"], kind=other["kind"], line=other["line"], why=ahead if a == key else back, state=mark, **({"basis": basis} if basis else {}), **names(db, other)))
        rows.sort(key=lambda r: (("approved", "paused", "found", "suggested").index(r["state"]), r["title"]))
        return dict(id=key, kind=unit["kind"], line=unit["line"], text=text[:1500], clipped=len(text) > 1500, links=rows[:64], more=max(0, len(rows)-64), **names(db, unit))


def rules(db, cfg, st):
    """Approved rules with their present state, for a person to read."""
    from .engine import resolve
    from .governance import rule_checks
    today, out = date.today(), []
    for n, rule in enumerate(cfg.get("rules", [])):
        known = collect.details(db, rule["source"])
        begins, ends = date.fromisoformat(rule["from"]), date.fromisoformat(rule["until"])
        revision, _ = governing(db, st["versions"], rule) if st.get("versions") else (None, None)
        mark = "paused" if revision != rule["sha256"] else "expired" if today >= ends else "not started" if today < begins else "active"
        checks = []
        if mark == "active" and ("check" in rule or "checks" in rule):
            now, _ = resolve(db, cfg, st, None, rule.get("scope", {}), today, set(), {n})
            checks = [dict({k: c[k] for k in ("status", "line", "target", "observed", "required", "unit", "code_unit", "reason", "variable", "lost") if k in c}) for c in rule_checks(db,now,cfg)]
        out.append(dict(name=rule["field"], title=rule.get("section", "").split(" > ")[-1] or known.get("title") or rule["source"], page=known.get("title") or rule["source"], owner=rule["owner"],
                        approved_by=rule.get("approved_by", ""), approved_at=rule.get("approved_at", ""), until=rule["until"], state=mark, quote=next((c["quote"] for c in [*rule.get("checks", []), *([rule["check"]] if "check" in rule else [])]), ""), source=rule["source"], section=rule.get("section", ""),
                        shared=rule["field"] in {*cfg.get("_shared", ()), *cfg.get("_waiting", ())}, waiting=rule["field"] in cfg.get("_waiting", ()), mine=not rule["source"].startswith("shared-"), numbered=linking.numbered(db, rule["source"], rule.get("section", "")), linked=len(rule.get("checks", []))+("check" in rule), code=[t.removeprefix("repo/") for t in rule.get("targets", [])], tickets=rule["tickets"], checks=checks))
    return out
