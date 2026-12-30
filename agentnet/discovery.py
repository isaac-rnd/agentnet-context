"""Extract reviewable statements. Only the rule resolver can establish authority."""
import re
from collections import defaultdict
from decimal import Decimal

MODAL = re.compile(r"\b(must(?: not| never)?|shall(?: not)?|may not|never|always|only|required)\b", re.I)
QUANTITY = re.compile(r"\b(\d+(?:\.\d+)?)\s+(second|minute|hour|day|week)s?\b", re.I)
SECONDS = dict(second=1, minute=60, hour=3600, day=86400, week=604800)


def statements(text):
    for line, content in enumerate(text.splitlines(), 1):
        for phrase in re.split(r"(?<=[.!?])\s+", content.strip()):
            if MODAL.search(phrase):
                yield line, phrase


def signature(phrase):
    text = " ".join(phrase.casefold().strip("-* .!?").split())
    matches = list(MODAL.finditer(text))
    if len(matches) != 1 or matches[0][0] in ("only", "required"):
        return None
    negative = matches[0][0].endswith(("not", "never"))
    values = []

    def convert(m):
        values.append(Decimal(m[1]) * SECONDS[m[2]])
        return "<duration>"

    template = QUANTITY.sub(convert, MODAL.sub("<rule>", text))
    if len(values) > 1:
        return None
    return template, negative, values


def conflicts(rules):
    seen = defaultdict(list)
    for rule in rules.values():
        for _, phrase in statements(rule["rule"]):
            sig = signature(phrase)
            if not sig:
                continue
            template, negative, values = sig
            for other, polarity, previous in seen[template]:
                if (negative != polarity and previous == values or
                        not negative and not polarity and previous != values):
                    yield f"Check possible conflicting requirements in {other} and {rule['id']}."
            seen[template].append((rule["id"], negative, values))


def discover(db, source):
    rows = db.execute("SELECT id,body,rev,kind FROM node WHERE origin=? ORDER BY rowid",
                      ("src/" + source,)).fetchall()
    if not rows:
        raise ValueError("Unknown source ID")
    for key, body, revision, kind in rows:
        for line, quote in statements(body):
            yield dict(id=key, kind=kind, revision=revision[:16], segment_line=line,
                       quote=quote, durations=[m[0] for m in QUANTITY.finditer(quote)])
