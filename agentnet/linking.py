"""Join a sentence on a page with the number in the code that carries it out.

An agent or a person suggests the pair. Everything here is checked without a model. Nothing here can approve: that
happens only on the review screen. After approval, `measure` compares the two whenever it is asked.
"""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import subprocess

from . import collect, facts, figures
from .features import COMMON, digest, terms
from .scan import SKIP, git, inventory

OPEN, EACH, LONG, SHORT = 20, 3, 400, 160
HOW = ("For each sentence, find the line in the code where its number is defined and send back: source, quote (copied exactly), sentence_number (one of numbers), file, line, code_number (as the code writes it) and why. "
       "Send the link also when the two numbers differ. Finding differences is the purpose. Leave a sentence out only when no code carries it out.")
KEYS = {"source", "quote", "sentence_number", "file", "line", "code_number"}
TESTS = re.compile(r"(^|/)(tests?|testing|t|__tests__|fixtures|examples?|docs?|node_modules|dist|vendor|third_party)/|(^|/)(test_|conftest)|[._](test|spec|stories)\.|(^|/)(package(-lock)?|tsconfig[^/]*|composer)\.json$|\.lock$")
WORDS = {**facts.NUMBER, **{w: n for n, w in zip(range(13, 20), "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())},
         **dict(twenty=20, thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90, half=.5, twice=2, double=2, triple=3)}
ORDINAL = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split(), 1) if w not in ("first", "second")}
# "an hour and a half", "two and a half years"
PART = re.compile(r"(?i)\b(an?|one|\d+|"+"|".join(facts.NUMBER)+r")\s+(?:(\w+)\s+and|and)\s+an?\s+(half|quarter)\b(?:\s+(\w+))?")
SAME = {"€": "euro", "eur": "euro", "$": "dollar", "usd": "dollar", "£": "pound", "gbp": "pound", "business day": "day", "attempt": "time", "character": "character", "%": "percent"}
# What a person can choose when the code does not state its unit.
UNITS = ("ms", "second", "minute", "hour", "day", "week", "month", "year", "percent", "euro", "dollar", "pound", "cent", "byte", "kb", "mb", "gb", "character", "time")


def flat(text):
    return " ".join(text.split())


def numbers(quote):
    """Every number a sentence writes, also as a word."""
    text = facts.plain(quote)
    out = [float(x.replace(",", "")) for x in re.findall(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?", text)]
    for m in facts.VALUE.finditer(text):
        if m["mag"] and m["num"][0].isdigit():
            out.append(float(m["num"].replace(",", ""))*{"k": 1000, "m": 1000000}[m["mag"].lower()])
    out += [value for value, _ in parts(text)]
    return out + [float(n) for w, n in {**WORDS, **ORDINAL}.items() if re.search(r"(?i)\b"+w+r"\b", text)]


def parts(text):
    """(number, unit) for an hour and a half, which is 1.5 hours."""
    for m in PART.finditer(text):
        whole = 1 if m[1].lower() in ("a", "an") else float(m[1]) if m[1].isdigit() else facts.NUMBER[m[1].lower()]
        yield whole+{"half": .5, "quarter": .25}[m[3].lower()], figures.UNIT.get((m[2] or m[4] or "").lower(), "")


def meaning(quote, number):
    """(operator, unit) that the sentence gives this number. Either may be empty."""
    text = facts.plain(quote)
    for v in facts.values(text):
        if float(v["number"]) == float(number):
            return v["op"] if v["op"] != "at" else "", SAME.get(v["unit"].lower(), v["unit"])
    if m := re.search(r"(?i)(?<![\w.,])([\d.,]*\d)\s?(euros?|eur|dollars?|usd|pounds?|gbp)\b", text):
        if float(m[1].replace(",", "")) == float(number):
            before = text[max(0, m.start()-32):m.start()].lower()
            op = next((o for o, p in facts.BEFORE if re.search(r"(?:^|(?<![\w]))(?:"+p+r")(?: the| a| an| any)?\s*$", before)), "")
            return op if op != "at" else "", SAME.get(m[2].lower(), m[2].lower().removesuffix("s"))
    for value, unit in parts(text):
        if value == float(number):
            return "", unit
    for w, n in {**WORDS, **ORDINAL}.items():
        if float(n) == float(number) and (m := re.search(r"(?i)\b"+w+r"\b(?: an?)?[\s-]+(\w+)", text)):
            unit = figures.UNIT.get(m[1].lower())
            if unit:
                return "", unit
    return "", ""


def place(cfg, origin):
    """The file behind repo/a.py or repo@other/a.py, or None when it would leave the project."""
    alias, _, rel = origin.partition("/")
    base = Path(cfg["_root"]) if alias == "repo" else (Path(cfg["_base"])/cfg.get("repositories", {}).get(alias[5:], "?")).resolve() if alias.startswith("repo@") else None
    if not base or not rel or ".." in Path(rel).parts or Path(rel).is_absolute():
        return None
    file = base/rel
    return file if file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(base.resolve()) else None


_read = {}


def rows(cfg, origin):
    """Numbers of one file as it is on disk now. None when the file is missing or cannot be read."""
    file = place(cfg, origin)
    if not file:
        return None
    st = file.stat()
    key, mark = (str(file), origin), (st.st_mtime_ns, st.st_size)
    if _read.get(key, (None,))[0] != mark:
        if len(_read) > 4000:
            _read.clear()
        _read[key] = (mark, figures.read(origin, file.read_text("utf8", "replace")) if st.st_size <= 1_000_000 else None)
    return _read[key][1]


def allowed(cfg, files=None):
    """Code and settings files of this project that may hold a linked number."""
    out = [k for k in (files or inventory(cfg)[1]) if k.startswith(("repo/", "repo@")) and k.endswith((".py", *figures.web.WEB, *figures.SETTINGS))]
    try:
        extra = [os.fsdecode(x) for x in git(Path(cfg["_root"]), "ls-files", "-z", "*.json", "*.ini", "*.cfg").split(b"\0") if x]
        out += ["repo/"+p for p in extra if not any(x in SKIP or x.startswith(".") for x in Path(p).parts) and not re.search(r"(?i)credential|private[-_]?key|secret|password", p)]
    except (subprocess.SubprocessError, OSError):
        pass
    return sorted({k for k in out if not TESTS.search(k.partition("/")[2])})


def governing_sections(db, cfg):
    """(source, section row) for every page that may hold a rule. Chat and tickets may not."""
    for r in db.execute("SELECT origin,ordinal,path,sha,body FROM section WHERE origin LIKE 'src/%' ORDER BY origin,ordinal"):
        name = r["origin"][4:]
        if name.startswith("shared-"):
            # A colleague approved this rule. Its file is changed in the repository.
            continue
        if any(s["id"] == name and s["kind"] in ("policy", "doc") for s in cfg.get("sources", [])) or collect.covers(cfg, name, "policy"):
            yield name, r


def verify(db, cfg, item, who="agent", files=None):
    """Return a row for the inbox. Raises ValueError with one short reason, which the agent may read."""
    def no(reason):
        raise ValueError(reason)
    if not isinstance(item, dict) or not KEYS <= set(item) or set(item)-KEYS-{"why"}:
        no("Give exactly source, quote, sentence_number, file, line, code_number and, if you like, why. sentence_number is the number that the sentence writes, such as 14")
    # Agents often write a number as text.
    plain = lambda v: (float(v) if "." in v else int(v)) if isinstance(v, str) and re.fullmatch(r"-?\d{1,15}(\.\d{1,9})?", v) else v
    item = {k: plain(v) if k in ("line", "sentence_number", "code_number") else v for k, v in item.items()}
    if not all(isinstance(item[k], str) for k in ("source", "quote", "file")) or type(item["line"]) is not int or any(type(item[k]) not in (int, float) for k in ("sentence_number", "code_number")):
        no("A field has the wrong type")
    quote = flat(item["quote"])
    if not 8 <= len(quote) <= LONG:
        no(f"Quote one sentence of 8 to {LONG} characters")
    hits = [(name, r) for name, r in governing_sections(db, cfg) if name == item["source"] and quote in flat(r["body"])]
    if not hits:
        no("This sentence is not in that source. Copy it exactly")
    whole = [(n, r) for n, r in hits if quote in {flat(u[1]) for u in facts.units(r["body"])}]
    if not whole:
        no("Quote the whole sentence, so that no condition is lost")
    if len(whole) > 1 or flat(whole[0][1]["body"]).count(quote) != 1:
        no("This sentence stands on the page more than once. A person must link it")
    if float(item["sentence_number"]) not in numbers(quote):
        no("The sentence does not hold that number")
    origin = item["file"] if item["file"].startswith(("repo/", "repo@")) else "repo/"+item["file"].removeprefix("./")
    if TESTS.search(origin.partition("/")[2]):
        no("Link the product code, not a test, example or vendored file")
    if origin not in (files if files is not None else allowed(cfg)):
        no("That file is not part of this project")
    found = rows(cfg, origin)
    if found is None:
        no("That file cannot be read")
    near = [r for r in found if abs(r["value"]-item["code_number"]) < 1e-9 and abs(r["line"]-item["line"]) <= 2]
    near = [r for r in near if r["line"] == item["line"]] or near
    near = [r for r in near if r["sure"]] if sum(r["sure"] for r in near) == 1 else near
    if len(near) != 1:
        here = sorted({r["value"] for r in found if abs(r["line"]-item["line"]) <= 1})[:6]
        no("That number is not on that line"+(f". AgentNet reads {', '.join(map(str, here))} there" if here else "") if not near else "That number stands there twice. Give its constant a name first")
    row = near[0]
    name, section = whole[0]
    says = re.sub(r"[^\w\s.,:;()%/=+'-]", "", flat(str(item.get("why") or "")))[:SHORT]
    return dict(id=digest([name, section["path"], quote, float(item["sentence_number"]), row["address"]])[:16], source=name, section=section["path"], sha=section["sha"], quote=quote,
                page=item["sentence_number"], at=row["address"], line=row["line"], says=says, who=who, made=datetime.now(timezone.utc).isoformat(), answer="")


def suggest(path, items, who="agent"):
    """Store checked pairs for a person. Returns one short outcome per pair, and never what others suggested."""
    from .store import config, connect, require_fresh
    if not isinstance(items, list) or not 1 <= len(items) <= OPEN:
        raise ValueError(f"Give a list of 1 to {OPEN} links")
    out = []
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(path)
        require_fresh(db, cfg)
        files = set(allowed(cfg))
        for item in items:
            try:
                row = verify(db, cfg, item, who, files)
                old = db.execute("SELECT answer FROM inbox WHERE id=?", (row["id"],)).fetchone()
                if old and old[0] == "wrong" and who == "agent":
                    raise ValueError("A person already said that this is the wrong number")
                if linked(cfg, row["source"], row["section"], row["at"]):
                    raise ValueError("This link is already approved")
                if who == "agent" and not (old and not old[0]):
                    if db.execute("SELECT COUNT(*) FROM inbox WHERE answer='' AND who='agent'").fetchone()[0] >= OPEN:
                        raise ValueError(f"{OPEN} suggestions are waiting. A person must decide first")
                    if db.execute("SELECT COUNT(*) FROM inbox WHERE answer='' AND source=? AND quote=?", (row["source"], row["quote"])).fetchone()[0] >= EACH:
                        raise ValueError("There are already several suggestions for this sentence")
                db.execute("INSERT OR REPLACE INTO inbox VALUES(:id,:source,:section,:sha,:quote,:page,:at,:line,:says,:who,:made,:answer)", row)
                out.append(dict(status="stored for a person", id=row["id"]))
            except ValueError as error:
                out.append(dict(status="refused", reason=str(error)))
        db.commit()
    return out


def guess(db, cfg, checks, source):
    """Keep what shared words suggested as ordinary suggestions. A person still decides, and an earlier answer stays."""
    files = {c["at"].partition("#")[0] for c in checks if "at" in c}
    for c in checks:
        if "at" in c:
            value = next((r["value"] for r in rows(cfg, c["at"].partition("#")[0]) or () if r["address"] == c["at"]), None)
            try:
                row = verify(db, cfg, dict(source=source, quote=c["quote"], sentence_number=c["expected"], file=c["at"].partition("#")[0], line=c["line"], code_number=value), "shared words", files)
                db.execute("INSERT OR IGNORE INTO inbox VALUES(:id,:source,:section,:sha,:quote,:page,:at,:line,:says,:who,:made,:answer)", row)
            except ValueError:
                pass


def rule_checks(rule):
    """Number links of one manifest rule, without the older kind of check."""
    return rule.get("checks", [])


def linked(cfg, source, section, at):
    return any(c["at"] == at for r in cfg.get("rules", []) if (r["source"], r.get("section")) == (source, section) for c in rule_checks(r))


def measure(cfg, check):
    """Compare one approved number with the code as it is now."""
    origin = check["at"].partition("#")[0]
    return judge(check, rows(cfg, origin))


def judge(check, found):
    """Compare one approved number with the numbers of one file. `found` is None when there is no such file."""
    out = dict(target=check["at"], required=[check["operator"] or "==", check["value"]], unit=check.get("unit", ""), quote=check["quote"])
    if found is None:
        return dict(out, status="unknown", lost=True, reason="The linked file is missing or cannot be read. Show AgentNet where the number is now")
    hit = [r for r in found if r["address"] == check["at"]]
    if len(hit) != 1:
        return dict(out, status="unknown", lost=True, reason="The linked number is no longer there. Show AgentNet where it is now")
    return dict(out, **compare(check["value"], check.get("unit", ""), check["operator"], hit[0], check.get("code_unit", "")))


def compare(value, unit, operator, row, code_unit=""):
    """match, drift or unknown for one page value and one number of the code. `operator` is the one that a person approved in the code, if any."""
    theirs = row["unit"] or code_unit
    equal = figures.same(value, unit or None, row["value"], theirs or None)
    seen = dict(observed=[row["op"] or "==", row["value"]], variable=row["name"] if row["role"] != "comparison" else row["key"], line=row["line"], code_unit=theirs or "")
    if equal is None:
        return dict(seen, status="unknown", reason=f"The page counts in {unit}s and the code in {theirs}s. A person must compare them")
    likely = figures.guess_unit(value, unit, row["value"]) if not equal and not theirs else None
    if likely:
        return dict(seen, status="unknown", likely_unit=likely, reason=f"This is the same if the code counts in {'milliseconds' if likely == 'ms' else likely+'s'}. Choose the unit below")
    changed = operator and row["op"] and "==" not in (operator, row["op"]) and operator != row["op"]
    if equal and not changed:
        return dict(seen, status="match")
    if operator and (unit == theirs or not theirs) and type(value) is int and figures.limit(operator, value) == figures.limit(row["op"], row["value"]):
        return dict(seen, status="match")
    return dict(seen, status="drift")


def excerpt(cfg, origin, line, around=3):
    from .redact import clean
    file = place(cfg, origin)
    text = clean(origin, file.read_text("utf8", "replace")) if file else None
    if text is None:
        return []
    text = text.split("\n")
    first = max(1, line-around)
    return [dict(line=n, text=text[n-1][:200]) for n in range(first, min(len(text), line+around)+1)]


def describe(cfg, row):
    """One suggestion as a person needs to see it. The result is computed here, never taken from the agent."""
    origin = row["at"].partition("#")[0]
    found = [r for r in rows(cfg, origin) or [] if r["address"] == row["at"]]
    operator, unit = meaning(row["quote"], row["page"])
    page = int(row["page"]) if float(row["page"]).is_integer() else row["page"]
    out = dict(id=row["id"], source=row["source"], section=row["section"], quote=row["quote"], page=dict(value=page, operator=operator, unit=unit), at=row["at"], says=row["says"], who=row["who"])
    if not found:
        return dict(out, status="gone")
    r = found[0]
    result = compare(page, unit, "", r)
    notes = []
    if result["status"] == "match" and figures.border((operator, page), (r["op"] or "", r["value"])):
        notes.append("The number is the same, but the line may be drawn one step apart. Compare the signs")
    if unit and not r["unit"] and result["status"] != "unknown":
        notes.append("The code does not say its unit")
    uses = list(dict.fromkeys(s for s, *_ in r.get("used", ()) if s))
    return dict(out, status=result["status"], line=r["line"], code=dict(value=r["value"], operator=r["op"] or "", unit=r["unit"] or "", name=result["variable"]), notes=notes,
                used=uses[:4], excerpt=excerpt(cfg, origin, r["line"]), **{k: result[k] for k in ("reason", "likely_unit") if k in result})


def waiting(db, cfg, source=None, section=None):
    """Open suggestions whose sentence is still on the page."""
    now = {(r["origin"][4:], r["path"]): r["sha"] for r in db.execute("SELECT origin,path,sha FROM section")}
    out = []
    for r in db.execute("SELECT * FROM inbox WHERE answer='' ORDER BY made,id").fetchall():
        if now.get((r["source"], r["section"])) == r["sha"] and (source is None or (source, section) == (r["source"], r["section"])) and not linked(cfg, r["source"], r["section"], r["at"]):
            out.append(describe(cfg, r))
    return [x for x in out if x["status"] != "gone"]


def answer(db, number, text):
    if not db.execute("UPDATE inbox SET answer=? WHERE id=? AND answer=''", (text, number)).rowcount:
        raise ValueError("This suggestion was already answered. Reload the page")


def approved_check(link, code_unit=""):
    """What an approved rule stores. The page decides the value. The code keeps its own unit and sign."""
    if code_unit and code_unit not in UNITS:
        raise ValueError("Choose one of the listed units")
    return dict(at=link["at"], operator=link["code"]["operator"] if link["code"]["operator"] != "==" else "", value=link["page"]["value"], unit=link["page"]["unit"],
                code_unit=link["code"]["unit"] or code_unit, quote=link["quote"])


def functions(db, link):
    """The indexed functions that hold or use a linked number, as rule targets. An agent that asks about them gets the rule."""
    origin, _, anchor = link["at"].partition("#")
    names = [s.rpartition(".")[2] for s in (anchor.partition(":")[0] if ":" in anchor else "", *link.get("used", ())) if s]
    return [f"{origin}#{n}" for n in dict.fromkeys(names) if db.execute("SELECT 1 FROM node WHERE origin=? AND name=? AND kind='symbol' LIMIT 1", (origin, n)).fetchone()][:5]


def sentences(path, limit=OPEN):
    """Sentences with a number that no approved check covers yet. Approved rules come first, then likely rules, then the rest."""
    from .store import config, connect, require_fresh
    out = []
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg = config(path)
        require_fresh(db, cfg)
        rules = {(r["source"], r.get("section")): r for r in cfg.get("rules", [])}
        likely = {(r["origin"], flat(f["quote"])) for r in db.execute("SELECT origin,data FROM fact WHERE kind='rule'") if (f := json.loads(r["data"]))}
        busy = {(r["source"], r["quote"]) for r in db.execute("SELECT source,quote FROM inbox WHERE answer=''")}
        dropped = {r[0] for r in db.execute("SELECT id FROM verdict")}
        for name, r in governing_sections(db, cfg):
            rule = rules.get((name, r["path"]))
            if digest(["src/"+name, r["path"], r["sha"]])[:20] in dropped and not rule:
                continue
            # A number that moved needs a new place, so its sentence is listed again.
            done = {flat(c["quote"]) for c in ([*(c for c in rule_checks(rule) if not measure(cfg, c).get("lost")), *([rule["check"]] if rule.get("check") else [])] if rule else ())}
            for _, quote, lead, header in facts.units(r["body"]):
                quote = flat(quote)
                if not 8 <= len(quote) <= LONG or quote in done or (name, quote) in busy or not numbers(quote):
                    continue
                rank = 0 if rule else 1 if ("src/"+name, quote) in likely else 2 if facts.values(facts.plain(quote), header) or facts.LIMITING.search(quote) else 3
                # A year, a date or a version is not a limit.
                if rank < 3 or not re.search(r"\b(?:19|20)\d\d\b|\bv?\d+\.\d+\.\d+|(?i:\bversion )\d", quote):
                    out.append((rank, name, r["ordinal"], dict(source=name, section=r["path"], quote=quote, numbers=[int(n) if n == int(n) else n for n in dict.fromkeys(numbers(quote))], **({"under": flat(header or lead)[:200]} if header or lead else {}))))
    out.sort(key=lambda x: x[:3])
    return dict(how=HOW, sentences=[x[3] for x in out[:limit]], more=max(0, len(out)-limit), waiting_for_a_person=len(busy))


def numbered(db, source, section):
    """Sentences of one section that hold a number, for a person who chooses the code."""
    row = db.execute("SELECT body FROM section WHERE origin=? AND path=? ORDER BY ordinal LIMIT 1", ("src/"+source, section or "")).fetchone()
    return [q for q in dict.fromkeys(flat(u[1]) for u in facts.units(row[0])) if 8 <= len(q) <= LONG and numbers(q)][:20] if row else []


def stem(word):
    for end, new in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(end) and len(word)-len(end) >= 3:
            return word[:-len(end)]+new
    return word


def bag(text):
    """Telling words of a text, without their endings."""
    return {stem(w) for w in terms(text) if w not in COMMON and len(w) > 1 and not w.isdigit()}


def likely(path, quote, number, query="", limit=12):
    """Places a person may mean, best first. Words sort this list. They are never a claim."""
    from .store import config
    cfg = config(path)
    operator, unit = meaning(quote, number)
    every = [r for origin in allowed(cfg) for r in rows(cfg, origin) or () if r["role"] not in ("position", "other", "math")]
    held = [bag(r["near"]+" "+r["name"]) for r in every]
    seen, want = Counter(w for h in held for w in h), bag(quote)
    asked, found = bag(query), []
    for r, h in zip(every, held):
        if asked and not asked <= h and query.strip() not in r["address"]:
            continue
        score = sum(math.log(1+len(every)/seen[w]) for w in (want | asked) & h)
        score *= 1.4 if unit and r["unit"] == unit else .6 if unit and r["unit"] else 1
        if figures.same(number, unit or None, r["value"], r["unit"]):
            score = score*1.3+.5
        if score or asked:
            found.append((score, r))
    found.sort(key=lambda x: (-x[0], x[1]["address"]))
    return [dict(at=r["address"], file=r["address"].partition("#")[0].removeprefix("repo/"), line=r["line"], value=r["value"], name=r["address"].partition("#")[2],
                 text="".join(x["text"].strip() for x in excerpt(cfg, r["address"].partition("#")[0], r["line"], 0))) for _, r in found[:limit]]
