"""Decide which approved rules belong to a request. A wrong rule is worse than no rule, so weak matches stay apart."""
from collections import Counter
from datetime import date
from difflib import get_close_matches
import re

from .proposals import identifier, keywords
from .store import governing

MEANING = ("Weak matches. Use one only if the request is about it. Otherwise ignore it and leave its code alone.")


def written(name, text):
    """True when the text writes this name as code. A plain English word that equals a function name is not a reference."""
    return identifier(name) or text.strip() == name or bool(
        re.search(r"`" + re.escape(name) + r"(?:\(\))?`|(?<![\w$])" + re.escape(name) + r"\(\)", text))


def active(rule, day):
    return date.fromisoformat(rule["from"]) <= day < date.fromisoformat(rule["until"])


def fitting(db, cfg, text, day):
    """Split the rules by how well they fit the words: {index: matched words} for strong and for weak matches."""
    rows = []
    for n, rule in enumerate(cfg.get("rules", [])):
        found = db.execute("SELECT path,body FROM section WHERE origin=? AND path=?", ("src/"+rule["source"], rule.get("section"))).fetchone()
        path, body = found or (rule.get("section") or "", "")
        # The subject is named by the nearest heading, the rule's own name and the code it governs.
        head = keywords(" ".join([path.split(" > ")[-1], rule["field"], *(t.rpartition("#")[2] for t in rule.get("targets", []))]))
        rows.append((n, rule, head, keywords(body) | head | keywords(rule["owner"])))
    uses = Counter(w for _, _, _, words in rows for w in words)
    asked = set(keywords(text))
    # A misspelled word still counts when it is close to exactly one word of a rule.
    asked |= {m[0] for w in asked - uses.keys() if len(w) >= 5 and len(m := get_close_matches(w, [u for u in uses if len(u) >= 4], 2, .84)) == 1}
    strong, weak = {}, {}
    for n, rule, head, words in rows:
        # A word that most rules share says little about any one of them.
        rare = lambda w: len(rows) < 3 or uses[w] <= len(rows)/2
        score = sum((2 if w in head else 1)*(1 if rare(w) else .5) for w in asked & words)
        if not score:
            continue
        shared = sorted(asked & words, key=lambda w: (w not in head, w))[:5]
        (strong if score >= 3 and len(shared) >= 2 and asked & head else weak)[n] = shared
    return strong, weak


def describe(db, cfg, st, numbers, day, words, limit=3):
    """Weak matches for a reply. The exact text is given so that the reader can judge, with no claim that it applies."""
    out = []
    for n in numbers:
        rule = cfg["rules"][n]
        revision, body = governing(db, st["versions"], rule)
        item = dict(name=rule["field"], source=rule["source"], owner=rule["owner"], **({"section": rule["section"]} if "section" in rule else {}),
                    **({"matched_on": words[n]} if words.get(n) else {"matched_on": ["governs code listed here"]}))
        if not active(rule, day):
            item["state"] = f"approval ended {rule['until']}" if day >= date.fromisoformat(rule["until"]) else f"starts {rule['from']}"
        elif revision != rule["sha256"] or body is None:
            item["state"] = "paused until a person reviews the changed text"
        else:
            item["rule"] = body[:500]
            if len(body) > 500:
                item["clipped"] = True
        out.append(item)
        if len(out) >= limit:
            break
    return out
