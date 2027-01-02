"""Compare every approved number with the code. No model, no network, and no index of the code."""
from collections import Counter
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
import subprocess

from . import __version__, linking, rulebook
from .features import digest
from .store import config, connect, governing, state

STATE = {"match": "agrees", "drift": "differs", "unknown": "not checked"}
SIGN = {">=": "at least", "<=": "at most", ">": "more than", "<": "less than", "==": "", "!=": "not"}


def plain(pair, unit=""):
    """[">=", 45] and "minute" as "at least 45 minutes"."""
    sign, value = pair
    value = int(value) if isinstance(value, float) and value.is_integer() else value
    many = "" if not unit or unit in ("percent", "ms", "kb", "mb", "gb") or not unit.isalpha() or value == 1 else "s"
    return " ".join(x for x in (SIGN.get(sign, sign), f"{value:,}" if isinstance(value, int) and abs(value) > 9999 else str(value), unit+many) if x)


def older(cfg, rule):
    """A check from before version 1.6 names a function and a variable. Find its number, so that it is read in the same way."""
    old = rule.get("check")
    if not old:
        return []
    origin, _, function = old["target"].partition("#")
    row = linking.figures.find(linking.rows(cfg, origin) or [], function, old["variable"])
    return [dict(at=row["address"] if row else f"{origin}#{function}:{old['variable']}", operator=old["operator"], value=old["expected"], unit="", code_unit="", quote=old["quote"])]


def check(path, only=None, root=None):
    """One row for every linked number of every approved rule, and the rules without one."""
    path = Path(path)
    cfg = config(path)
    if root:
        cfg = dict(cfg, _root=str(root))
    today, out, bare = date.today(), [], []
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        st = state(db)
        for rule in cfg.get("rules", []):
            page = governing(db, st["versions"], rule)[0] if st.get("versions") else None
            begins, ends = date.fromisoformat(rule["from"]), date.fromisoformat(rule["until"])
            why = ("The page changed. A person must read it again" if page != rule["sha256"] else "The approval ended on "+rule["until"] if today >= ends else
                   "The rule starts on "+rule["from"] if today < begins else "")
            base = dict(rule=rule["field"], owner=rule["owner"], approved_by=rule.get("approved_by", ""), source=rule["source"])
            links = [*rule.get("checks", []), *older(cfg, rule)]
            if not links:
                bare.append(rule["field"])
            for link in links:
                if only and link["at"].partition("#")[0] not in only:
                    continue
                row = dict(status="unknown", reason=why, target=link["at"], required=[link["operator"] or "==", link["value"]], unit=link["unit"], quote=link["quote"]) if why else linking.measure(cfg, link)
                out.append(dict(base, **row))
    return dict(results=[dict({k: v for k, v in r.items() if k != "status"}, result=STATE[r["status"]]) for r in out], without_number=bare, unreadable=cfg.get("_unreadable", {}), not_committed=cfg.get("_waiting", []),
                agrees=sum(r["status"] == "match" for r in out), differs=sum(r["status"] == "drift" for r in out), not_checked=sum(r["status"] == "unknown" for r in out))


def show(root, ref, file):
    """One file of a commit, or of the working folder when ref is None. None when it is not there."""
    from .scan import git
    if ref is None:
        path = Path(root)/file
        return path.read_text("utf8", "replace") if path.is_file() and not path.is_symlink() and path.stat().st_size <= 1_000_000 else None
    try:
        raw = git(root, "show", f"{ref}:{file}")
    except subprocess.SubprocessError:
        return None
    return raw.decode("utf8", "replace") if len(raw) <= 1_000_000 else None


def shared(root, ref):
    """({name: rule}, {name: reason}) from the rules folder of one commit or of the working folder."""
    from .scan import git
    if ref is None:
        return rulebook.load(root)
    good, bad = {}, {}
    for name in git(root, "ls-tree", "-r", "-z", "--name-only", ref, "--", rulebook.FOLDER+"/").decode("utf8", "replace").split("\0")[:500]:
        if name.endswith(".md") and name.count("/") == 2:
            stem = name.rpartition("/")[2][:-3]
            rule, reason = rulebook.read(stem, show(root, ref, name) or "")
            if rule:
                good[stem] = rule
            else:
                bad[stem] = reason
    return good, bad


def owners(root, ref):
    """Whether CODEOWNERS names someone for the rules folder. Whether their review is required is a setting that is not visible here."""
    for file in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        text = show(root, ref, file)
        if text is None:
            continue
        who = []
        for entry in text.splitlines():
            words = entry.split("#")[0].split()
            if words and re.fullmatch(r"\*|\*\*|/?\.agentnet(/|/\*\*?|/rules(/|/\*\*?|/\*\.md)?)?", words[0]):
                who = words[1:]
        return bool(who)
    return False


def commit(root, ref):
    from .scan import git
    try:
        return git(root, "rev-parse", "--verify", "--end-of-options", ref+"^{commit}").decode().strip()
    except subprocess.SubprocessError:
        raise ValueError(f"Git does not know {ref[:80]}. Fetch the full history first") from None


def change(root, base, head=None):
    """Judge one change by the shared rules from before it. Reads Git only: no index, no model, and no project code runs."""
    from .scan import git
    root = Path(git(root, "rev-parse", "--show-toplevel").decode().strip())
    base, head = commit(root, base), commit(root, head) if head else None
    rules, bad = shared(root, base)
    after, bad_after = shared(root, head)
    span = [base, head] if head else [base]
    fields = git(root, "diff", "--name-status", "-M", "-z", *span, "--").decode("utf8", "replace").split("\0")
    touched, moved, i = set(), {}, 0
    while i < len(fields)-1:
        if fields[i][:1] in ("R", "C"):
            touched.update(fields[i+1:i+3])
            if fields[i][0] == "R":
                moved[fields[i+1]] = fields[i+2]
            i += 3
        else:
            touched.add(fields[i+1])
            i += 2
    if head is None:
        touched.update(x for x in git(root, "ls-files", "-z", "--others", "--exclude-standard").decode("utf8", "replace").split("\0") if x)
    held = {}

    def numbers(ref, file):
        if (ref, file) not in held:
            text = show(root, ref, file)
            held[ref, file] = None if text is None else linking.figures.read("repo/"+file, text)
        return held[ref, file]
    day, rows = date.today(), []
    for name, rule in sorted(rules.items()):
        ended = day >= date.fromisoformat(rule["until"])
        for check in rule["checks"]:
            file = check["at"][5:].partition("#")[0]
            new = moved.get(file, file)
            was = linking.judge(check, numbers(base, file))
            now = was if file not in touched else linking.judge(dict(check, at=check["at"].replace("repo/"+file, "repo/"+new, 1)), numbers(head, new))
            a, b = was["status"], now["status"]
            same = was.get("observed") == now.get("observed")
            kind = ("lost" if a != "unknown" else "not found") if b == "unknown" else ("breaks" if a != "drift" or not same else "still differs") if b == "drift" else "fixed" if a != "match" else "agrees"
            rows.append(dict({k: v for k, v in now.items() if k not in ("status", "lost")}, rule=name, title=rule["title"], owner=rule["owner"], approved_by=rule["approved_by"], approved_at=rule["approved_at"],
                             result=kind, touched=file in touched, **({"before": was["observed"]} if "observed" in was and not same else {}), **({"ended": rule["until"]} if ended else {}), **({"moved_from": file} if new != file else {})))
    edited = []
    for name in sorted(rules.keys() | after.keys() | bad_after.keys()):
        old, new = rules.get(name), after.get(name)
        if name in bad_after and name not in bad:
            edited.append(dict(rule=name, change="cannot be read", reason=bad_after[name]))
        elif old and not new and name not in bad_after:
            edited.append(dict(rule=name, change="removed"))
        elif new and not old:
            edited.append(dict(rule=name, change="added", numbers=[plain(["==", c["value"]], c["unit"]) for c in new["checks"]]))
        elif old and new and any(old[k] != new[k] for k in ("checks", "sha256", "owner", "approved_by", "from", "until", "targets")):
            values = lambda r: [plain(["==", c["value"]], c["unit"]) for c in r["checks"]]
            edited.append(dict(rule=name, change="edited", **({"before": values(old), "after": values(new)} if values(old) != values(new) else {})))
    # In a shortened history the oldest commit seems to add every file, so it says nothing about an edit.
    cut = Path(root, git(root, "rev-parse", "--git-path", "shallow").decode().strip())
    cut = set(cut.read_text("utf8").split()) if cut.is_file() else set()
    recent = []
    for entry in git(root, "log", "--since=30.days", "--format=%H%x09%an%x09%ad%x09%s", "--date=short", "-20", base, "--", rulebook.FOLDER+"/").decode("utf8", "replace").splitlines():
        sha, who, when, what = (entry.split("\t", 3)+["", "", ""])[:4]
        if sha not in cut:
            recent.append(dict(commit=sha[:10], author=who[:60], date=when, subject=what[:120]))
    tree = lambda ref, place="": git(root, "rev-parse", f"{ref}^{{tree}}" if not place else f"{ref}:{place}").decode().strip()
    try:
        folder = tree(base, rulebook.FOLDER)
    except subprocess.SubprocessError:
        folder = ""
    out = dict(format=1, version=__version__, base=base, head=head or "working folder", **({"tree": tree(head)} if head else {}), rules_tree=folder, day=day.isoformat(), results=rows, edited_rules=edited, recent_rule_edits=recent, short_history=bool(cut),
               unreadable_rules=bad, rules_have_owner=owners(root, base), counts=dict(sorted(Counter(r["result"] for r in rows).items())), files=len(touched))
    return dict(out, digest=digest({k: v for k, v in out.items() if k not in ("recent_rule_edits", "short_history")}))


def place(row):
    return row["target"].partition("#")[0].removeprefix("repo/") + (f" line {row['line']}" if row.get("line") else "")


def hook(event):
    """Answer one Claude Code event after an edit. Silent unless the edited file holds a linked number that no longer fits."""
    from .live import locate
    edited = (event.get("tool_input") or {}).get("file_path") if isinstance(event, dict) else None
    if event.get("hook_event_name") != "PostToolUse" or not isinstance(edited, str):
        return None
    file = Path(edited)
    found = locate(file.parent if file.parent.is_dir() else event.get("cwd") or ".")
    if not found:
        return None
    from .scan import git
    root = Path(git(file.parent, "rev-parse", "--show-toplevel").decode().strip())
    if not file.resolve().is_relative_to(root):
        return None
    done = check(found[1], {"repo/"+file.resolve().relative_to(root).as_posix()}, root)
    differ = [r for r in done["results"] if r["result"] == "differs"]
    lost = [r for r in done["results"] if r["result"] == "not checked" and "no longer there" in r.get("reason", "")]
    if differ:
        lines = [f"{r['rule']}: {place(r)} now says {plain(r['observed'], r.get('code_unit', ''))}. A person approved {plain(['==', r['required'][1]], r['unit'])} (owner {r['owner']}): \"{r['quote']}\"" for r in differ]
        return dict(decision="block", reason="AgentNet: this file does not match an approved business rule.\n"+"\n".join(lines)+"\nChange the code to the approved number, or ask the user. Do not change the rule.")
    if lost:
        return dict(hookSpecificOutput=dict(hookEventName="PostToolUse", additionalContext="AgentNet: this file no longer holds the number that was linked to "+", ".join(sorted({r["rule"] for r in lost}))+
                                            ". Tell the user, so that they can link it again in agentnet app. Keep the approved number: "+"; ".join(f"{plain(['==', r['required'][1]], r['unit'])}" for r in lost)+"."))
    return None


def install(root, remove=False):
    """Ask Claude Code to run the check after every edit in this project. Other settings in the file stay as they are."""
    import shlex
    import sys
    file = Path(root)/".claude"/"settings.local.json"
    if file.is_symlink() or file.parent.is_symlink():
        raise ValueError("Replace the linked .claude folder or file with a regular one first")
    try:
        data = json.loads(file.read_text("utf8")) if file.exists() else {}
        groups = data.setdefault("hooks", {}).setdefault("PostToolUse", [])
        if not isinstance(groups, list):
            raise TypeError
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{file} holds settings in a form that AgentNet does not know. Nothing was changed") from None
    command = shlex.join([sys.executable, "-I", str(Path(__file__).resolve().with_name("stdio.py")), "check", "--hook"])
    ours = lambda h: isinstance(h, dict) and "agentnet" in str(h.get("command", "")) and str(h.get("command", "")).endswith("check --hook")
    groups[:] = [g for g in groups if not (isinstance(g, dict) and g.get("hooks") and all(map(ours, g["hooks"])))]
    if not remove:
        groups.append(dict(matcher="Edit|Write|MultiEdit", hooks=[dict(type="command", command=command, timeout=20)]))
    if not groups:
        del data["hooks"]["PostToolUse"]
    if not data["hooks"]:
        del data["hooks"]
    file.parent.mkdir(exist_ok=True)
    temporary = file.with_suffix(".agentnet")
    temporary.write_text(json.dumps(data, indent=2)+"\n", encoding="utf8")
    temporary.replace(file)
    return str(file)
