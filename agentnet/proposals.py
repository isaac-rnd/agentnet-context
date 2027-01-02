"""Rank sections that look like business rules and connect each one to the code it may govern.

Nothing here governs. A person reviews a proposal and the exact text is pinned in the manifest.
"""
from collections import Counter
from contextlib import closing
from datetime import date
import json
import re

from . import collect, facts
from .engine import node, walk
from .features import COMMON, digest, identifier, keywords, terms
from . import figures
from .governance import CHECKED, comparisons, constants
from .linking import approved_check, functions, rows
from .inference import primary
from .store import config, connect, state

OPPOSITE = {">=": "<", "<=": ">", ">": "<=", "<": ">="}


def target(row):
    return f"{row['origin']}#{row['name']}"


def symbols(db):
    """Words in each indexed function, and which functions carry a word in their name."""
    words, names, seen = {}, {}, Counter()
    for r in db.execute("SELECT id,name,body FROM node WHERE kind='symbol' AND id NOT LIKE '%~part'"):
        named, words[r["id"]] = keywords(r["name"]), keywords(r["name"]+" "+r["body"])
        seen.update(words[r["id"]])
        for w in named:
            names.setdefault(w, []).append(r["id"])
    # A word found in many functions says little about any one of them.
    common = {w for w, n in seen.items() if len(words) >= 20 and n > max(5, .1*len(words))}
    return dict(words=words, names=names, common=common)


def code_links(db, origin, path, text, quotes, index):
    """Candidate symbols with the reason each one was suggested. Strongest evidence first."""
    found, tickets = {}, []

    def add(row, basis, score, **why):
        key = target(row)
        if row["kind"] == "symbol" and not row["id"].endswith("~part") and key not in found:
            found[key] = dict(target=key, basis=basis, score=score, line=row["line"], id=row["id"], **why)

    # Names written in the section itself.
    names = {n for n in re.findall(r"[A-Za-z_$][\w$]{2,}", text) if identifier(n)}
    names |= {n for n in re.findall(r"`([A-Za-z_$][\w$]{2,})(?:\(\))?`|\b([A-Za-z_]\w{2,})\(\)", text) for n in n if n}
    for name in sorted(names)[:60]:
        rows = db.execute("SELECT * FROM node WHERE name=? AND kind='symbol' AND id NOT LIKE '%~part' LIMIT 2", (name,)).fetchall()
        if len(rows) == 1:
            add(rows[0], "named in this section", 3)
    # Tickets and changes that link this page to code.
    for key, steps in walk(db, [origin], 3, 80).items():
        row = node(db, key)
        if row["kind"] == "ticket" and len(tickets) < 8 and key != origin:
            tickets.append(row["origin"][4:])
        elif row["kind"] == "symbol" and steps and any(rel in ("links_to", "mentions", "names") for _, rel, _ in steps):
            # The path must pass through another record. An English word that matches a function name is not a link.
            through = [name for step in steps for k in (step[0], step[2]) if k.startswith("src/")
                       for name in [primary(k)[4:]] if name != origin[4:]]
            if through and identifier(row["name"]):
                add(row, "linked through " + through[0], 2)
    # Shared wording is weak evidence. One rule sentence must cover most of itself in one symbol.
    for quote in quotes:
        wanted = keywords(path.split(" > ")[-1]+" "+quote)-index["common"]
        if not 2 <= len(wanted) <= 24:
            continue
        for key in {k for w in wanted for k in index["names"].get(w, ())}:
            shared = wanted & index["words"][key]
            if len(shared) >= 2 and len(shared) >= .5*len(wanted):
                add(node(db, key), "shared words", min(len(shared)/len(wanted), 1)*1.5, words=sorted(shared)[:6])
    return sorted(found.values(), key=lambda x: (-x["score"], x["target"]))[:6], sorted(set(tickets))


def compare(db, cfg, rules, links):
    """Line up a number on the page with a number the code compares against."""
    out = []
    for link in links:
        row = node(db, link["id"])
        if not row["origin"].endswith(CHECKED) or node(db, row["id"]+"/1~part"):
            continue
        known = comparisons(row, constants(db, row))
        for rule in rules:
            amounts = [v for v in rule.get("values", []) if type(v["number"]) is int]
            if len(amounts) != 1 or re.findall(r"(?<!\w)-?\d+(?:\.\d+)?", rule["quote"]) != [str(amounts[0]["number"])]:
                continue
            amount = amounts[0]
            unit = amount["unit"].strip("$€£ ").casefold()
            named = [v for v in known if unit and unit in {t.removesuffix("s") for t in terms(v)}]
            chosen = named if len(named) == 1 else list(known) if len(known) == 1 and link["score"] >= 2 else []
            if not chosen:
                continue
            (operator, number), line = known[chosen[0]]
            wanted = amount["op"]
            if wanted not in OPPOSITE:
                wanted = operator
            elif (wanted[0] != operator[0]) and operator in OPPOSITE:
                # The code tests the opposite side of the same boundary.
                wanted = OPPOSITE[wanted]
            figure = figures.find(rows(cfg, link["target"].partition("#")[0]) or [], link["target"].partition("#")[2], chosen[0])
            out.append(dict(**({"at": figure["address"]} if figure else {}), target=link["target"], variable=chosen[0], operator=wanted, expected=amount["number"], quote=rule["quote"],
                            observed=[operator, number], line=line,
                            status="match" if [operator, number] == [wanted, amount["number"]] else "different"))
    return out


def pattern(rule):
    """Wording without its numbers, used to notice pages that disagree."""
    return keywords(re.sub(r"\d[\d,.]*", " ", rule["quote"]))


def load(db, origin=None):
    """Sections holding at least one rule, with every fact found in them."""
    where, args = ("WHERE f.origin=?", (origin,)) if origin else ("", ())
    groups = {}
    for r in db.execute(f"""SELECT f.origin,f.ordinal,f.kind,f.data,s.path,s.sha,s.size,s.last FROM fact f
                            JOIN section s ON s.origin=f.origin AND s.ordinal=f.ordinal {where}
                            ORDER BY f.origin,f.ordinal,f.rowid""", args):
        g = groups.setdefault((r["origin"], r["ordinal"]), dict(origin=r["origin"], section=r["path"], sha256=r["sha"],
                              size=r["size"], ordinal=r["ordinal"], last=r["last"], facts=[]))
        g["facts"].append(json.loads(r["data"]))
    return [g for g in groups.values() if any(f["kind"] == "rule" for f in g["facts"])]


def text_of(db, group):
    return "\n".join(r[0] for r in db.execute("SELECT body FROM section WHERE origin=? AND ordinal BETWEEN ? AND ? ORDER BY ordinal",
                                              (group["origin"], group["ordinal"], group["last"]))).rstrip()


def proposal_id(group):
    return digest([group["origin"], group["section"], group["sha256"]])[:20]


def propose(db, cfg, limit=50, source=None):
    """Return the most useful proposals first: numbers that differ from code, then code links, then the rest."""
    groups = load(db, "src/"+source if source else None)
    approved = {(r["source"], r.get("section")): r for r in cfg.get("rules", [])}
    rejected = {r[0] for r in db.execute("SELECT id FROM verdict")}
    numeric = [(g, f, pattern(f)) for g in groups for f in g["facts"] if f["kind"] == "rule" and f.get("values")]
    old = {r[0] for r in db.execute("SELECT DISTINCT origin FROM fact WHERE kind='replaces' AND json_extract(data,'$.value')='outdated'")}
    waiting, done = [], 0
    for g in groups:
        rule = approved.get((g["origin"][4:], g["section"]))
        g["id"] = proposal_id(g)
        if g["id"] in rejected or rule and rule["sha256"] == g["sha256"]:
            done += 1
            continue
        if rule:
            g["changed"] = True
        rules = [f for f in g["facts"] if f["kind"] == "rule"]
        g["score"] = 3*bool(rule) - 3*(g["origin"] in old) + sum(1 if f.get("values") else .4 for f in rules[:5])
        waiting.append(g)
    # Linking is the costly part, so only the likeliest sections are linked.
    waiting.sort(key=lambda g: (-g["score"], g["origin"], g["ordinal"]))
    cards, index = [], symbols(db)
    for g in waiting[:max(limit*3, 60)]:
        name = g["origin"][4:]
        rules = [f for f in g["facts"] if f["kind"] == "rule"]
        text = text_of(db, g)
        links, tickets = code_links(db, g["origin"], g["section"], text, [f["quote"] for f in rules], index)
        checks = [c for c in compare(db, cfg, rules, links) if text.count(c["quote"]) == 1]
        others = []
        for f in rules:
            mine = pattern(f) if f.get("values") else set()
            for other, fact, theirs in numeric:
                if other is g or len(mine) < 3 or len(mine & theirs) < .7*len(mine | theirs):
                    continue
                a, b = ({(v["number"], v["unit"]) for v in x["values"]} for x in (f, fact))
                if a != b and {u for _, u in a} & {u for _, u in b} and len(others) < 3:
                    others.append(dict(id=other["origin"][4:], section=other["section"], quote=fact["quote"],
                                       outdated=other["origin"] in old, **collect.details(db, other["origin"][4:])))
        card = dict(id=g["id"], source=name, section=g["section"], sha256=g["sha256"], text=text, bindable=g["size"] <= 6000,
                    facts=[{k: v for k, v in f.items() if k not in ("offset", "id")} for f in g["facts"]], code=links, checks=checks,
                    tickets=tickets, disagrees=others, outdated=g["origin"] in old, owner=next((f["value"] for f in g["facts"] if f["kind"] == "owner"), ""),
                    **collect.details(db, name), **({"changed": True} if g.get("changed") else {}))
        card["score"] = g["score"] + 4*any(c["status"] == "different" for c in checks) + 2*bool(checks) + 2*bool(others) + (links[0]["score"] if links else 0)
        cards.append(card)
    cards.sort(key=lambda c: (-c["score"], c["source"], c["section"]))
    return dict(proposals=cards[:limit], waiting=len(waiting), decided=done)


def bare(db, cfg, source, section):
    """A card for a section that the rule finder passed over, because someone linked a number of it."""
    s = db.execute("SELECT origin,ordinal,path,sha,size,last FROM section WHERE origin=? AND path=? ORDER BY ordinal LIMIT 1", ("src/"+source, section)).fetchone()
    group = dict(origin=s["origin"], ordinal=s["ordinal"], section=s["path"], sha256=s["sha"], size=s["size"], last=s["last"])
    found = [json.loads(r[0]) for r in db.execute("SELECT data FROM fact WHERE origin=? AND ordinal=?", (s["origin"], s["ordinal"]))]
    return dict(id=proposal_id(group), source=source, section=s["path"], sha256=s["sha"], text=text_of(db, group), bindable=s["size"] <= 6000, facts=[{k: v for k, v in f.items() if k not in ("offset", "id")} for f in found],
                code=[], checks=[], tickets=[], disagrees=[], outdated=False, owner=next((f["value"] for f in found if f["kind"] == "owner"), ""), score=0, notes=[], **collect.details(db, source))


def slug(text):
    words = [w for w in terms(text.split(" > ")[-1]) if w not in COMMON and not w.isdigit()]
    return "_".join(words)[:48] or "rule"


def listing(path, limit=20, source=None):
    """Compact list for a terminal. Full text stays on the review screen."""
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        found = propose(db, config(path), limit, source)
        ready = bool(state(db).get("ready"))
    return dict(ready=ready, waiting=found["waiting"], decided=found["decided"], proposals=[dict(
        id=c["id"], source=c["source"], section=c["section"], **{k: c[k] for k in ("title", "changed") if k in c},
        rules=[f["quote"] for f in c["facts"] if f["kind"] == "rule"][:3], code=[dict(target=x["target"], basis=x["basis"]) for x in c["code"][:2]],
        differs=[dict(target=x["target"], page=[x["operator"], x["expected"]], code=x["observed"]) for x in c["checks"] if x["status"] == "different"],
        disagrees=[x["id"] for x in c["disagrees"]]) for c in found["proposals"]])


def build_rule(card, choice, who, today=None, links=(), db=None):
    """Turn a reviewer's choices into one manifest rule. Everything is checked against the reviewed card."""
    today = today or date.today()

    def line(name, low, high):
        value = choice.get(name)
        if not isinstance(value, str) or not low <= len(value.strip()) <= high or "\n" in value:
            raise ValueError(f"Check the {name} field")
        return value.strip()
    if not card["bindable"]:
        raise ValueError("This section is over 6,000 characters. Split it on the page first")
    field, owner = line("field", 1, 64), line("owner", 2, 80)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", field):
        raise ValueError("Name the rule with lowercase letters, digits and underscores")
    start, end = date.fromisoformat(line("from", 10, 10)), date.fromisoformat(line("until", 10, 10))
    if not start < end or end <= today:
        raise ValueError("The end date must be in the future and after the start date")
    targets, tickets = choice.get("targets", []), choice.get("tickets", [])
    if not all(isinstance(x, list) and all(isinstance(v, str) for v in x) for x in (targets, tickets)) or (
            not targets and not tickets and not choice.get("links") and choice.get("anywhere") is not True):
        raise ValueError("Choose the code or the ticket that this rule governs, or confirm that it has none")
    if not set(targets) <= {c["target"] for c in card["code"]}:
        raise ValueError("Choose code from the suggested list")
    picked = choice.get("links") or []
    if not isinstance(picked, list) or len(picked) > 10 or not all(isinstance(x, dict) and set(x) <= {"id", "unit"} for x in picked):
        raise ValueError("Choose numbers from this page")
    by_id = {x["id"]: x for x in links}
    if not {x.get("id") for x in picked} <= by_id.keys():
        raise ValueError("A suggested number changed. Reload the page")
    chosen = [(by_id[x["id"]], x.get("unit") or "") for x in picked]
    for link, _ in chosen:
        targets = [*targets, *(t for t in functions(db, link) if t not in targets)][:20]
    rule = dict(source=card["source"], section=card["section"], sha256=card["sha256"], tickets=sorted(set(tickets)), field=field, owner=owner,
                **{"from": start.isoformat(), "until": end.isoformat()}, approved_by=who, approved_at=today.isoformat())
    if targets:
        rule["targets"] = sorted(set(targets))
    if chosen:
        rule["checks"] = [approved_check(link, unit) for link, unit in chosen]
    if choice.get("check") is not None:
        index = choice["check"]
        if type(index) is not int or not 0 <= index < len(card["checks"]) or card["checks"][index]["target"] not in targets:
            raise ValueError("Choose the code that the number check reads")
        rule["check"] = {k: card["checks"][index][k] for k in ("target", "variable", "operator", "expected", "quote")}
    return rule
