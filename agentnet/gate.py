"""Compare every approved number with the code. No model, no network, and no index of the code."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path

from . import linking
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
    return dict(results=[dict({k: v for k, v in r.items() if k != "status"}, result=STATE[r["status"]]) for r in out], without_number=bare,
                agrees=sum(r["status"] == "match" for r in out), differs=sum(r["status"] == "drift" for r in out), not_checked=sum(r["status"] == "unknown" for r in out))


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
