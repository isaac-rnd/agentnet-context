"""Short notes from people, attached to an approved rule, a function or a ticket.

Notes live in plain files beside the manifest or in the repository, never in the index, so a sync, a new
connection or a rebuilt index cannot lose them. They are background. They never approve or change a rule.
"""
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile

from .features import canonical, digest
from .scan import SENSITIVE_PATTERN
from .store import config, connect, governing, locked, require_fresh, state

SHARED = ".agentnet-notes.jsonl"
LENGTH, MOST, LARGEST = 600, 500, 600_000
MEANING = "Background from people, not approved rules. A reviewed rule always wins."


def files(path, cfg):
    return {"private": Path(path).resolve().with_suffix(".notes.jsonl"), "shared": Path(cfg["_root"])/SHARED}


def valid(note):
    text = lambda key, low, high: isinstance(note.get(key), str) and low <= len(note[key]) <= high
    about = note.get("about") if isinstance(note, dict) else None
    if not isinstance(about, dict) or not all(isinstance(v, str) and len(v) <= 600 for v in about.values()):
        return False
    return (set(about) in ({"source", "section", "sha256"}, {"code", "sha256"}, {"ticket"}) and re.fullmatch("[0-9a-f]{8}", str(note.get("id")))
            and text("text", 1, LENGTH) and text("by", 2, 80) and re.fullmatch(r"\d{4}-\d\d-\d\d", str(note.get("at")))
            and "\n" not in note["by"] and "\0" not in note["text"] and not SENSITIVE_PATTERN.search(note["text"]))


def parse(raw):
    """Read one note per line. A damaged line, such as a merge conflict, never hides the others."""
    notes, damaged = [], 0
    for line in raw.decode("utf-8", errors="replace").split("\n"):
        try:
            note = json.loads(line) if line.strip() else None
        except (ValueError, RecursionError):
            note = {}
        if note is not None:
            if isinstance(note, dict) and valid(note):
                notes.append(note)
            else:
                damaged += 1
    return notes, damaged


def raw(file):
    if file.is_symlink():
        raise ValueError("Use a regular file for notes")
    if not file.exists():
        return b""
    if file.stat().st_size > LARGEST:
        raise ValueError(f"{file.name} is too large. Remove old notes")
    return file.read_bytes()


def load(path, cfg):
    """Every readable note. A workspace with per-reader access has none, because notes carry no access list."""
    if "access_file" in cfg:
        return [], 0
    found, damaged, seen = [], 0, set()
    for place, file in files(path, cfg).items():
        try:
            notes, bad = parse(raw(file))
        except (ValueError, OSError):
            notes, bad = [], 1
        damaged += bad
        for note in notes[-MOST:]:
            if note["id"] not in seen:
                seen.add(note["id"])
                found.append(dict(note, place=place))
    return sorted(found, key=lambda n: (n["at"], n["id"]), reverse=True), damaged


def replace(file, before, after):
    """Swap the complete file, and stop if someone else changed it meanwhile."""
    handle, temporary = tempfile.mkstemp(dir=file.parent, prefix=".agentnet-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(after)
        if file.exists():
            os.chmod(temporary, file.stat().st_mode & 0o777)
        elif file.name == SHARED:
            os.chmod(temporary, 0o644)
        with locked(file):
            if raw(file) != before:
                raise ValueError("The notes changed. Try again")
            os.replace(temporary, file)
    finally:
        Path(temporary).unlink(missing_ok=True)


def check(text, who):
    """Validate before anything is written, so a review never saves a rule and then loses its note."""
    text, who = " ".join(str(text).split()), " ".join(str(who).split())
    sample = dict(id="0"*8, text=text, by=who, at="2000-01-01", about=dict(ticket="x"))
    if not valid(sample):
        raise ValueError(f"Write 1 to {LENGTH} characters without passwords or keys, and give your name")
    return text, who


def write(path, cfg, text, who, about, share=False):
    if "access_file" in cfg:
        raise ValueError("Notes need a workspace without an access grant")
    text, who = check(text, who)
    file = files(path, cfg)["shared" if share else "private"]
    before = raw(file)
    if len(parse(before)[0]) >= MOST:
        raise ValueError(f"This file holds {MOST} notes. Remove some first")
    note = dict(id=secrets.token_hex(4), at=date.today().isoformat(), by=who, text=text, about=about)
    if not valid(note):
        raise ValueError("That subject is too long for a note")
    replace(file, before, before+(b"\n" if before and not before.endswith(b"\n") else b"")+canonical(note).encode()+b"\n")
    return note


def body(db, origin, name):
    """Digest of one uniquely named function, or None."""
    rows = db.execute("SELECT id,body FROM node WHERE origin=? AND name=? AND kind IN ('symbol','test') ORDER BY rowid", (origin, name)).fetchall()
    whole = [r for r in rows if not r["id"].endswith("~part")]
    return digest("\n".join(r["body"] for r in rows).encode()) if len(whole) == 1 else None


def subject(db, cfg, rule=None, code=None, ticket=None):
    """Turn what a person typed into an exact subject."""
    if sum(x is not None for x in (rule, code, ticket)) != 1:
        raise ValueError("Attach the note to one thing: --rule, --code or --ticket")
    if rule is not None:
        found = {(r["source"], r.get("section", ""), r["sha256"]) for r in cfg.get("rules", []) if rule in (r["field"], r["source"])}
        if len(found) != 1:
            names = ", ".join(sorted({r["field"] for r in cfg.get("rules", [])})[:12]) or "none yet"
            raise ValueError(f"Name one approved rule. Available: {names}")
        source, section, sha = found.pop()
        return dict(source=source, section=section, sha256=sha)
    if ticket is not None:
        if not db.execute("SELECT 1 FROM node WHERE origin=? AND kind='ticket' LIMIT 1", ("src/"+ticket,)).fetchone():
            raise ValueError("That ticket is not connected")
        return dict(ticket=ticket)
    origin, _, name = code.rpartition("#")
    if origin:
        origin = origin if re.match(r"repo(@[\w-]+)?/", origin) else "repo/"+origin
        origins = [origin]
    else:
        origins = [r[0] for r in db.execute("SELECT DISTINCT origin FROM node WHERE name=? AND kind IN ('symbol','test') LIMIT 3", (name,))]
        if len(origins) > 1:
            raise ValueError("Several files have that name. Use one of: "+", ".join(o.removeprefix("repo/")+"#"+name for o in origins))
    sha = body(db, origins[0], name) if origins else None
    if not sha:
        raise ValueError("Name one function, such as shop/dispatch.py#signal_delay")
    return dict(code=origins[0]+"#"+name, sha256=sha)


def standing(db, cfg, st, note):
    """Whether a note still describes what it was written about."""
    about = note["about"]
    if "ticket" in about:
        return "current"
    if "code" in about:
        now = body(db, *about["code"].rsplit("#", 1))
        return "current" if now == about["sha256"] else "code changed" if now else "code not found"
    for r in cfg.get("rules", []):
        # Teammates may use another record name for the same approved text.
        if r["sha256"] == about["sha256"]:
            return "current" if governing(db, st["versions"], r)[0] == r["sha256"] else "rule changed"
    return "rule changed" if any((r["source"], r.get("section", "")) == (about["source"], about["section"]) for r in cfg.get("rules", [])) else "rule not approved here"


def relevant(db, cfg, st, notes, rules, targets, ticket):
    """Notes for the rules, functions and ticket in one answer. Notes about a changed rule are only counted."""
    pairs = {(r["id"][4:], r.get("section", "")) for r in rules.values()}
    digests = {r["sha256"] for r in cfg.get("rules", []) if (r["source"], r.get("section", "")) in pairs}
    found, review = [], 0
    for note in notes:
        about = note["about"]
        if "ticket" in about:
            hit, label = about["ticket"] == ticket, "ticket "+about["ticket"]
        elif "code" in about:
            hit, label = about["code"] in targets, about["code"]
        else:
            hit, label = about["sha256"] in digests or (about["source"], about["section"]) in pairs, "rule "+about["source"]
        if not hit:
            continue
        now = standing(db, cfg, st, note)
        if now in ("current", "code changed"):
            found.append(dict(text=note["text"], by=note["by"], written=note["at"], about=label, **({"code_changed_since": True} if now != "current" else {})))
        else:
            review += 1
    return found, review


def listing(path):
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg, st = config(path), state(db)
        notes, damaged = load(path, cfg)
        return dict(notes=[dict({k: n[k] for k in ("id", "text", "by", "at", "place")}, about={k: v for k, v in n["about"].items() if k != "sha256"},
                                status=standing(db, cfg, st, n)) for n in notes], **({"unreadable_lines": damaged} if damaged else {}))


def add(path, text, who, rule=None, code=None, ticket=None, share=False):
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg = config(path)
        require_fresh(db, cfg)
        note = write(path, cfg, text, who, subject(db, cfg, rule, code, ticket), share)
    return dict(id=note["id"], place="shared" if share else "private",
                **({"next": f"Commit {SHARED} so your team gets this note"} if share else {}))


def change(path, number, keep=False, who=None, reviewed=False):
    """Remove a note, or confirm that it still holds for the current rule or code."""
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg = config(path)
        if keep and not reviewed:
            require_fresh(db, cfg)
        for place, file in files(path, cfg).items():
            before = raw(file)
            lines, hit = [x+b"\n" for x in before.split(b"\n") if x.strip()], None
            for i, line in enumerate(lines):
                note = next(iter(parse(line)[0]), None)
                if note and note["id"] == number:
                    hit = i
                    break
            if hit is None:
                continue
            if keep:
                about = note["about"]
                if "code" in about:
                    about = subject(db, cfg, code=about["code"])
                elif "source" in about:
                    now = [r for r in cfg.get("rules", []) if (r["source"], r.get("section", "")) == (about["source"], about["section"])]
                    if len({r["sha256"] for r in now}) != 1:
                        raise ValueError("Approve the changed rule first")
                    about = dict(about, sha256=now[0]["sha256"])
                lines[hit] = canonical(dict(note, about=about, confirmed_by=check("x", who)[1], confirmed_at=date.today().isoformat())).encode()+b"\n"
            else:
                del lines[hit]
            replace(file, before, b"".join(lines))
            return dict(id=number, place=place, status="confirmed" if keep else "removed")
    raise ValueError("No note has that ID")


def person():
    """Notes speak for people, so an agent cannot store its own guess as team knowledge."""
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise ValueError("Notes are written by people. Run this in your own terminal")
