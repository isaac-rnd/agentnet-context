"""Approved rules in the repository, so that a whole team uses the same ones and a build server can read them.

One readable Markdown file per rule in .agentnet/rules. The text is for people. The block under "For AgentNet" holds
the approval and the linked numbers. Git and the team's review decide who may change a file, not this program.
"""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
import sys

from . import documents

FOLDER = ".agentnet/rules"
MARK, SOURCE = "For AgentNet", "shared-"
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
SIGNS = ("", ">=", "<=", "<", ">", "!=")
NOTE = ("This file was written by `agentnet app`. Everyone who can read this repository can read it.\n"
        "A change here changes an approved rule, so let the owner review it.")


def line(value, low, high):
    return isinstance(value, str) and low <= len(value.strip()) <= high and "\n" not in value


def read(name, text):
    """(rule, None) or (None, reason) for one file. Nothing in a file can raise or reach outside the project."""
    if not NAME.fullmatch(name) or len(text) > 40_000:
        return None, "The file name or size is not allowed"
    from .scan import SENSITIVE_PATTERN
    if SENSITIVE_PATTERN.search(text):
        return None, "The file looks like it holds a secret"
    found = documents.sections(text)
    last = [s for s in found if s["path"] == MARK]
    block = re.search(r"```json\n(.*?)\n```", last[0]["body"], re.S) if len(last) == 1 else None
    first = next((s for s in found if s["level"] == 1 and s["path"] != MARK), None)
    try:
        data = json.loads(block[1]) if block else None
        checks = data["checks"]
        targets = data.get("targets", [])
        good = (data["format"] == 1 and data["name"] == name and first and line(data["owner"], 2, 80) and line(data["approved_by"], 2, 80)
                and date.fromisoformat(data["approved_at"]) and date.fromisoformat(data["from"]) < date.fromisoformat(data["until"])
                and isinstance(checks, list) and len(checks) <= 10 and isinstance(targets, list) and len(targets) <= 20
                and all(isinstance(t, str) and re.fullmatch(r"[^#\n]{1,300}#[\w$]{1,200}", t) for t in targets)
                and all(set(c) == {"at", "operator", "value", "unit", "code_unit", "quote"} and re.fullmatch(r"[^#\n]{1,300}#[^\n]{1,300}", c["at"]) and c["operator"] in SIGNS
                        and type(c["value"]) in (int, float) and all(isinstance(c[k], str) and len(c[k]) <= 400 for k in ("unit", "code_unit", "quote")) for c in checks))
    except (ValueError, TypeError, KeyError, AttributeError):
        good = False
    if not good or any(".." in Path(x).parts or x.startswith("/") for x in [*targets, *(c["at"] for c in checks)]):
        return None, "The part for AgentNet cannot be read"
    from .linking import flat, numbers
    for c in checks:
        # Loosening the number and forgetting the sentence would otherwise go unnoticed.
        if c["quote"] and (float(c["value"]) not in numbers(c["quote"]) or c["quote"] not in flat(first["body"])):
            return None, "The sentence and the number in this file do not belong together"
    own = [dict(c, at="repo/"+c["at"]) for c in checks]
    return dict(field=name, title=first["path"], section=first["path"], sha256=first["sha"], owner=data["owner"].strip(), approved_by=data["approved_by"].strip(), approved_at=data["approved_at"],
                checks=own, targets=["repo/"+t for t in targets], tickets=[], page=data.get("page") if isinstance(data.get("page"), dict) else {}, **{"from": data["from"], "until": data["until"]}), None


_seen = {}


def load(root):
    """({name: rule}, {name: reason}) for the files that are on disk now."""
    folder, good, bad = Path(root)/FOLDER, {}, {}
    if folder.is_symlink() or not folder.is_dir() or folder.parent.is_symlink():
        return good, bad
    for file in sorted(folder.glob("*.md"))[:500]:
        if file.is_symlink() or not file.is_file():
            bad[file.stem] = "Links are not followed"
            continue
        st = file.stat()
        mark = (st.st_mtime_ns, st.st_size)
        if _seen.get(str(file), (None,))[0] != mark:
            _seen[str(file)] = (mark, read(file.stem, file.read_text("utf8", "replace")))
        rule, reason = _seen[str(file)][1]
        if rule:
            good[file.stem] = dict(rule, _file=str(file))
        else:
            bad[file.stem] = reason
    return good, bad


_blobs = {}


def committed(root):
    """({name: (rule, text)}, {name: reason}) as in the last commit. An edit that nobody committed cannot change an approved rule."""
    import subprocess
    from .scan import git
    good, bad = {}, {}
    try:
        listed = git(root, "ls-tree", "-r", "-z", "HEAD", "--", FOLDER+"/").decode("utf8", "replace").split("\0")
        for entry in listed[:500]:
            head, _, name = entry.partition("\t")
            if not name.endswith(".md") or name.count("/") != 2:
                continue
            stem, (mode, _, blob) = name.rpartition("/")[2][:-3], head.split(" ")
            if (stem, blob) not in _blobs:
                text = git(root, "cat-file", "blob", blob).decode("utf8", "replace") if mode.startswith("100") else ""
                _blobs[stem, blob] = (*read(stem, text), text)
            rule, reason, text = _blobs[stem, blob]
            if rule:
                good[stem] = (rule, text)
            else:
                bad[stem] = reason
    except (OSError, ValueError, subprocess.SubprocessError):
        # A project without a commit has no shared rules yet.
        return {}, {}
    return good, bad


def merge(cfg):
    """Add the team's rules to a loaded project. For a rule that this person approved too, the shared file decides the number, and the page still decides whether it is paused."""
    on_disk, broken = load(cfg["_root"])
    found, bad = committed(cfg["_root"])
    shared = {k: v[0] for k, v in found.items()}
    plain = lambda r: {k: v for k, v in r.items() if k != "_file"}
    waiting = {k for k in on_disk.keys() | shared.keys() if k not in on_disk or k not in shared or plain(on_disk[k]) != shared[k]} | (broken.keys()-bad.keys())
    cfg["_shared"], cfg["_unreadable"], cfg["_waiting"] = sorted(shared), bad, sorted(waiting)
    if not shared or "access_file" in cfg:
        return
    mine = {r.get("field"): r for r in cfg.get("rules", []) if isinstance(r, dict)}
    cfg["rules"], cfg["sources"] = list(cfg.get("rules", [])), list(cfg.get("sources", []))
    for name, rule in shared.items():
        if name in mine:
            if name in on_disk and name in waiting and on_disk[name]["checks"] == mine[name].get("checks", []):
                # This person just approved another number. It counts here at once, and for the team after the commit.
                continue
            at = cfg["rules"].index(mine[name])
            keep = {k: v for k, v in mine[name].items() if k != "check"}
            cfg["rules"][at] = dict(keep, **{k: rule[k] for k in ("checks", "owner", "approved_by", "approved_at", "from", "until")}, **({"targets": rule["targets"]} if rule["targets"] else {}))
        else:
            cfg["sources"].append(dict(id=SOURCE+name, kind="doc", path=str(Path(cfg["_root"])/FOLDER/(name+".md")), _text=found[name][1]))
            cfg["rules"].append(dict({k: v for k, v in rule.items() if k not in ("title", "page")}, source=SOURCE+name))


def render(rule, text, page, private=False):
    """The file for one rule. `text` is the approved section. With `private`, the words of the page stay out."""
    lines = text.split("\n")
    title = re.sub(r"^#{1,6}\s+", "", lines[0]).strip() if lines and re.match(r"#{1,6}\s", lines[0]) else rule["field"].replace("_", " ").capitalize()
    checks = [dict(c, at=c["at"].removeprefix("repo/"), quote="" if private else c["quote"]) for c in rule.get("checks", [])]
    if private:
        from .gate import plain
        title = rule["field"].replace("_", " ").capitalize()
        body = "\n".join([f"The approved number is {plain(['==', c['value']], c['unit'])}." for c in checks] or ["The text of this rule is kept private."])+f"\n\nOwner: {rule['owner']}"
        page = {}
    else:
        rest = lines[1:] if re.match(r"#{1,6}\s", lines[0]) else lines
        # Headings inside the section stay below its title, so that no text can pose as the part for AgentNet.
        body = "\n".join(re.sub(r"^#{1,6}(?=\s)", lambda m: "#"*max(2, len(m[0])), x) for x in rest).strip()
    data = dict(format=1, name=rule["field"], owner=rule["owner"], approved_by=rule.get("approved_by") or rule["owner"], approved_at=rule.get("approved_at") or rule["from"],
                **{"from": rule["from"], "until": rule["until"]}, **({"page": page} if page else {}), targets=[t.removeprefix("repo/") for t in rule.get("targets", [])], checks=checks)
    return f"# {title}\n\n{body}\n\n# {MARK}\n\n{NOTE}\n\n```json\n{json.dumps(data, indent=2, ensure_ascii=False)}\n```\n"


def share(path, name, private=False):
    """Write one approved rule into the repository. It is never committed or pushed from here."""
    from . import collect
    from .redact import PRIVATE, VENDOR
    from .scan import SENSITIVE_PATTERN
    from .store import config, connect, governing, state
    raw = json.loads(Path(path).read_text("utf8"))
    own = [r for r in raw.get("rules", []) if r.get("field") == name]
    if len(own) != 1:
        raise ValueError("No rule with this name was approved on this computer" if not own else "Several rules have this name. Withdraw one first")
    rule, cfg = own[0], config(path)
    if not NAME.fullmatch(name):
        raise ValueError("This rule needs a shorter name")
    if any(not t.startswith("repo/") for t in [*rule.get("targets", []), *(c["at"] for c in rule.get("checks", []))]):
        raise ValueError("A rule that reaches into another repository cannot be shared from here")
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        revision, text = governing(db, state(db)["versions"], rule)
        known = collect.details(db, rule["source"])
    if revision != rule["sha256"] or text is None:
        raise ValueError("The page changed. Review the rule again before you share it")
    page = {k: v for k, v in dict(id=rule["source"], address=known.get("url", ""), section=rule.get("section", "")).items() if v}
    out = render(rule, text, page, private)
    if SENSITIVE_PATTERN.search(out) or PRIVATE.search(out) or VENDOR.search(out):
        raise ValueError("This text looks like it holds a secret, so it was not written")
    checked, reason = read(name, out)
    if not checked:
        raise ValueError("This rule cannot be written as a file. "+reason)
    folder = Path(cfg["_root"])/FOLDER
    if folder.is_symlink() or folder.parent.is_symlink() or (folder/(name+".md")).is_symlink():
        raise ValueError("Replace the linked .agentnet folder with a regular one first")
    folder.mkdir(parents=True, exist_ok=True)
    (folder/(name+".md")).write_text(out, encoding="utf8")
    return dict(shared=name, file=f"{FOLDER}/{name}.md", private=private, **({"ignored": True} if ignored(cfg["_root"], f"{FOLDER}/{name}.md") else {}))


def ignored(root, file):
    """Some projects leave every folder that starts with a dot out of Git. Then a normal `git add` skips the rule without a word."""
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--", file], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def unshare(path, name):
    from .store import config
    file = Path(config(path)["_root"])/FOLDER/(name+".md")
    if not NAME.fullmatch(name) or file.is_symlink() or not file.is_file():
        raise ValueError("This rule is not shared")
    file.unlink()
    return dict(unshared=name, file=f"{FOLDER}/{name}.md")


def refresh(path, name):
    """Write a shared rule again after this person changed it, in the same form, public or private."""
    from .store import config
    file = Path(config(path)["_root"])/FOLDER/(str(name)+".md")
    if file.is_file() and not file.is_symlink():
        rule, _ = read(file.stem, file.read_text("utf8", "replace"))
        try:
            return share(path, name, private=bool(rule) and not rule["page"])
        except ValueError as problem:
            # The approval on this computer stands. Only the file for the team could not be written.
            print(f"  The shared file of {name} was not updated. {problem}", file=sys.stderr, flush=True)
    return None


def whatif(path, name, value):
    """What a new number would touch, as far as it can be found. Reads only."""
    from .facts import units as statements
    from .gate import plain
    from .linking import bag, flat, likely, meaning, measure, numbers
    from .store import config, connect, require_fresh
    if type(value) not in (int, float) or not abs(value) < 1e15:
        raise ValueError("Give one number")
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg = config(path)
        require_fresh(db, cfg)
        rule = next((r for r in cfg.get("rules", []) if r["field"] == name), None)
        if not rule or not rule.get("checks"):
            raise ValueError("No approved rule with this name" if not rule else "Link a number to this rule first")
        first = rule["checks"][0]
        old, unit, quote = first["value"], first["unit"], first["quote"]
        places = []
        for c in rule["checks"]:
            if c["value"] != old or c["unit"] != unit:
                continue
            now = measure(cfg, dict(c, value=value))
            where = c["at"].partition("#")[0].removeprefix("repo/")+(f", line {now['line']}" if now.get("line") else "")
            places.append(dict(where=where, name=now.get("variable", c["at"].partition("#")[2]), now=plain(["==", now["observed"][1]], now.get("code_unit", "")) if now.get("observed") else "not found", change=now["status"] != "match"))
        units = [r[0] for t in rule.get("targets", []) for r in db.execute("SELECT id FROM unit WHERE origin=? AND name=? AND kind IN ('symbol','test')", (t.partition("#")[0], t.partition("#")[2]))]
        kind = lambda k: db.execute("SELECT id,name,origin,line,kind FROM unit WHERE id=?", (k,)).fetchone()
        seen, front, tests, callers = set(units), list(units), [], []
        for _ in range(3):
            after = []
            for k in front:
                for (a,) in db.execute("SELECT src FROM link WHERE dst=? AND rel='possible_call' ORDER BY src LIMIT 50", (k,)).fetchall():
                    if a not in seen and (row := kind(a)):
                        seen.add(a)
                        (tests if row["kind"] == "test" else callers).append(row)
                        after.append(a)
            front = after
        say = lambda r: dict(name=r["name"], where=f"{r['origin'].partition('/')[2]}, line {r['line']}")
        # Another page counts only when it writes the old number in the same unit and shares two telling words with the rule.
        telling, pages = bag(quote or name.replace("_", " ")), []
        for s in db.execute("SELECT origin,path,body FROM section WHERE origin LIKE 'src/%' ORDER BY origin,ordinal"):
            if s["origin"] == "src/"+rule["source"] and s["path"] == rule.get("section") or s["origin"].startswith("src/"+SOURCE):
                continue
            for _, q, _, _ in statements(s["body"]):
                q = flat(q)
                if float(old) in numbers(q) and meaning(q, old)[1] in (unit, "") and len(bag(q+" "+s["path"].rpartition(" > ")[2]) & telling) >= 2:
                    pages.append(dict(title=s["path"].split(" > ")[0] or s["origin"][4:], source=s["origin"][4:], quote=q[:240]))
                    break
        users = [say(kind(k)) for k in units][:10]+[say(r) for r in callers[:10]]
        borders = [value-1, value, value+1] if type(value) is int and value > 0 else []
    linked = {c["at"] for c in rule["checks"]}
    maybe = [x for x in likely(path, quote, old, limit=30) if x["at"] not in linked and x["value"] == old][:5] if quote else []
    return dict(rule=name, old=old, new=value, unit=unit, places=places, functions=users, tests=[say(r) for r in tests[:15]], pages=pages[:10],
                maybe=[dict(where=f"{x['file']}, line {x['line']}", text=x["text"][:160]) for x in maybe], borders=borders)


def page(path):
    """One self-contained page for people who do not read code."""
    import html
    from importlib.resources import files
    from .context import rules
    from .gate import check, plain
    from .store import config, connect, state
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        cfg = config(path)
        every = rules(db, cfg, state(db))
    found = {}
    for r in check(path)["results"]:
        found.setdefault(r["rule"], []).append(r)
    esc, out = lambda s: html.escape(str(s), quote=True), []
    word = {"agrees": ("ok", "The code agrees"), "differs": ("warn", "The code differs"), "not checked": ("quiet", "Not checked")}
    for r in every:
        rows = found.get(r["name"], [])
        worst = next((s for s in ("differs", "not checked", "agrees") if any(x["result"] == s for x in rows)), None)
        mark = ("warn", {"paused": "Paused. The page changed", "expired": "The approval ended", "not started": "Not started yet"}[r["state"]]) if r["state"] != "active" else word[worst] if worst else ("quiet", "No number linked")
        numbers = "".join(f"<tr><td>{esc(plain(['==', x['required'][1]], x['unit']))}</td><td>{esc(plain(['==', x['observed'][1]], x.get('code_unit', ''))) if x.get('observed') else 'not found'}</td></tr>" for x in rows)
        out.append(f"<article><div class=top><h2>{esc(r['title'])}</h2><span class='tag {mark[0]}'>{esc(mark[1])}</span></div>"+(f"<blockquote>{esc(r['quote'])}</blockquote>" if r["quote"] else "")
                   + (f"<table><tr><th>The page says</th><th>The code does</th></tr>{numbers}</table>" if numbers else "")
                   + f"<p class=by>Owner: <b>{esc(r['owner'])}</b>. Approved by {esc(r['approved_by'] or 'a person')} {esc(r['approved_at'] and 'on '+r['approved_at'])}. Valid until {esc(r['until'])}. Page: {esc(r['page'])}</p></article>")
    counts = [sum(1 for r in every if any(x["result"] == s for x in found.get(r["name"], []))) for s in ("agrees", "differs")]
    lead = f"{len(every)} approved {'rule' if len(every) == 1 else 'rules'}. The code agrees with {counts[0]} and differs from {counts[1]}." if every else "No rule is approved yet."
    template = files("agentnet").joinpath("rulebook.html").read_text("utf8")
    return template.replace("@NAME@", esc(Path(cfg["_root"]).name)).replace("@DAY@", date.today().isoformat()).replace("@LEAD@", esc(lead)).replace("@RULES@", "\n".join(out))
