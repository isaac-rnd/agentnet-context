"""Results in plain sentences for a person at a terminal. Programs that read the output still get JSON."""
import json
import sys

from .features import canonical


def many(n, one, more=None):
    return f"{n:,} {one if n == 1 else more or one+'s'}"


def sync(r):
    size = r.get("indexed")
    out = [f"Read your project: {many(size, 'file or record', 'files and records')}, {many(r['edges'], 'link')}." if "indexed" in r else "Already up to date."]
    words = {"ok": "up to date", "partial": "more to read, run agentnet sync again", "stale": "not reachable, showing the last copy", "lost": "access lost, its pages were removed", "failed": "could not be read"}
    for name, c in r.get("collections", {}).items():
        moved = ", ".join(f"{c[k]} {k}" for k in ("added", "changed", "removed") if c.get(k))
        out.append(f"  {name}: {many(c.get('items', 0), 'item')}, {words.get(c['status'], c['status'])}" + (f" ({moved})" if moved else "") + (f". {c['error']}" if c.get("error") else ""))
    if r.get("skipped"):
        out.append(f"Left out {many(r['skipped']['total'], 'file')} that may hold a secret: {', '.join(r['skipped']['files'][:5])}" + (" and more" if r["skipped"]["total"] > 5 else ""))
    if r.get("replace_token"):
        out.append(f"An earlier version stored a badly formatted token for {', '.join(r['replace_token'])}. It is deleted now. Create a new token and revoke the old one.")
    return out


def rules(r):
    if not r["proposals"]:
        return ["No rules are waiting for review."]
    differ = sum(bool(p["differs"]) for p in r["proposals"])
    out = [f"Found {many(len(r['proposals']), 'possible rule')}" + (f". {differ} {'differs' if differ == 1 else 'differ'} from your code." if differ else ".")]
    for p in r["proposals"][:10]:
        out.append(f"\n  {p['section'].split(' > ')[-1] or p['source']}  ({p.get('title') or p['source']})")
        out += [f"    “{q}”" for q in p["rules"][:1]]
        out += [f"    Code says {d['code'][0]} {d['code'][1]} in {d['target'].removeprefix('repo/')}" for d in p["differs"][:1]]
    return [*out, "", "Review them with: agentnet app"]


def connections(r):
    if not r["collections"]:
        return ["Nothing is connected yet. Start with: agentnet app"]
    return sync(dict(collections={c["id"]: c for c in r["collections"]}))[1:]


def assist(r):
    from .reply import brief
    b = brief(r)
    out = [{"bypass": "This is a small local edit, so no rule was checked.", "unmatched": "Nothing approved matches this request.", "clarify": "AgentNet needs an answer first.",
            "incomplete": "There was not enough room for an answer."}.get(b["status"], "This is what your agent would be told.")]
    for rule in b.get("rules", []):
        out += ["", f"Rule: {rule['name']}  (owner {rule['owner']}" + (f", approved by {rule['approved_by']}" if rule.get("approved_by") else "") + ")", *("  "+x for x in rule["rule"].split("\n") if x.strip() and not x.startswith("#"))]
        if rule.get("matched_on"):
            out.append(f"  Matched on: {', '.join(rule['matched_on'])}")
    for c in b.get("checks", []):
        out.append(f"  {c['code'].removeprefix('repo/')}: " + (f"the code says {c['code_says']}, the rule says {c['rule_says']}" if c["status"] == "drift" else "the code matches the rule" if c["status"] == "match" else "not checked"))
    for p in b.get("possible_rules", []):
        out += ["", f"Maybe relevant: {p['name']}" + (f" ({p['state']})" if p.get("state") else f", matched on {', '.join(p['matched_on'])}")]
    if b.get("unreviewed"):
        out += ["", f"Nobody has approved a rule from {', '.join(b['unreviewed']['pages'])} yet. Review it with: agentnet app"]
    code = [c for c in b.get("code", []) if "why" in c]
    if code:
        out += ["", "Likely code:", *(f"  {c['id'].removeprefix('repo/')}  {c['why']}" for c in code)]
    if b.get("tests"):
        out += ["", "Tests that use it:", *(f"  {t.removeprefix('repo/')}" for t in b["tests"])]
    return [*out, *(["", *b["questions"]] if b.get("questions") else []), *(["", "Other approved rules: "+", ".join(b["other_rules"])] if b.get("other_rules") else [])]


def onboard(r):
    found = [many(r["functions"], "function"), many(r["tests"], "test"), many(r["pages"], "page")]
    out = ["This project is set up." if r["created"] else "This project was already set up. It is up to date now.", f"Found {', '.join(found[:2])} and {found[2]} in {r['root']}", "Nothing in your project was changed."]
    if not r["functions"]:
        out += ["", "No functions were found. AgentNet reads functions in Python, JavaScript, TypeScript, Java, Go and Rust.", "Rules from your documents still work. Approve them without code."]
    return [*out, "", "Next:", "  agentnet agents add    Connect Claude Code, Codex and Copilot", "  agentnet app           Connect your documents and approve rules"]


def start(r):
    p = r["project"]
    out = ["This project is set up." if p["created"] else "This project was already set up.", f"Found {many(p['functions'], 'function')} and {many(p['tests'], 'test')}. Nothing in your project was changed."]
    for f in r["files"]:
        out.append(f"  {f['name']}: " + (f"added, {many(f['sections'], 'section')}" if "sections" in f else f["reason"]))
    out += [f"  {a['agent']}: {a['status']}" + (f". {a['reason']}" if a.get("reason") else "") for a in r["agents"]]
    out += ["", f"{many(r['sentences'], 'sentence')} in your documents {'holds' if r['sentences'] == 1 else 'hold'} a number."] if r["files"] or r["sentences"] else ["", "No document is connected yet. Add one with: agentnet start policy.docx"]
    ready = any(a["status"] in ("connected", "already connected", "updated") for a in r["agents"])
    if ready and r["sentences"]:
        out += ["", "Next:", "  1. Restart your agent in this project and say:  Link our rules to the code", "  2. Run  agentnet app  and approve what is right", "  3. Run  agentnet check", "", "Your agent's model will read these sentences and parts of your code."]
    else:
        out += ["", "Next: run  agentnet app  to connect documents, approve rules and choose their numbers"]
    return out


def add(r):
    out = [f"{'Added' if r['added'] else 'This is what would be read from'} {r['id']}: {many(len(r['sections']), 'section')}"]
    out += ["  "+"  "*max(0, s["level"]-1)+(s["section"].split(" > ")[-1] or "(text before the first heading)") for s in r["sections"][:12]]
    if len(r["sections"]) > 12:
        out.append(f"  and {len(r['sections'])-12} more")
    out += [f"Note: {n}" for n in r["notes"][:5]]
    return [*out, "", "Next: agentnet sync, then agentnet app to approve rules" if r["added"] else "Nothing was added. Run it again without --preview to add it."]


def connect(r):
    out = [f"{'Connected' if r['added'] else 'This is what would be read from'} {r['id']}: {many(r['items'], 'item')}", *(f"  {s['title']}" for s in r["sample"])]
    if r["items"] > len(r["sample"]):
        out.append(f"  and {r['items']-len(r['sample']):,} more")
    why = {"sensitive": "may hold a secret", "oversize": "too long", "empty": "no text"}
    if r["skipped"]:
        out.append("Left out: " + ", ".join(f"{n} {why.get(k, k)}" for k, n in r["skipped"].items()))
    return [*out, "", "Next: agentnet sync, then agentnet app to approve rules" if r["added"] else "Nothing was connected. Run it again without --preview to connect it."]


def check(r):
    from .gate import place, plain
    out = []
    for x in sorted(r["results"], key=lambda x: ["differs", "not checked", "agrees"].index(x["result"])):
        out.append({"differs": "DIFFERS      ", "not checked": "not checked  ", "agrees": "agrees       "}[x["result"]]+x["rule"])
        if x["result"] == "differs":
            out += [f"    Approved: {plain(x['required'] if not x.get('unit') or x['required'][0] == '==' else ['==', x['required'][1]], x.get('unit', ''))}   “{x['quote']}”",
                    f"    Code:     {plain(['==', x['observed'][1]], x.get('code_unit', ''))}   {place(x)}", f"    Owner:    {x['owner']}"]
        elif x.get("reason"):
            out.append("    "+x["reason"])
    if not r["results"] and not r["without_number"]:
        return ["No rule is approved yet. Open agentnet app to approve one."]
    out += ["", f"{r['differs']} {'differs' if r['differs'] == 1 else 'differ'}, {r['agrees']} {'agrees' if r['agrees'] == 1 else 'agree'}, {r['not_checked']} not checked."]
    out += [f"Not used: {name}. {why}" for name, why in r.get("unreadable", {}).items()]
    if r.get("not_committed"):
        out.append("Not committed yet, so your team does not have it and the last commit counts: "+", ".join(r["not_committed"]))
    if r["without_number"]:
        out += [f"{many(len(r['without_number']), 'approved rule has', 'approved rules have')} no linked number: {', '.join(r['without_number'][:8])}", "Tell your agent: Link our rules to the code. Or choose the number in agentnet app."]
    return [*out, "This compares numbers. It does not replace your tests or a review."]


def share(r):
    if "unshared" in r:
        return [f"Removed {r['file']}. Commit the change, so that your team stops using it."]
    return [f"Wrote {r['file']}"+(" without the words of the page." if r["private"] else "."), "Everyone who can read this repository can read it. Commit it when you are ready.", *([f"Git leaves this folder out in this project, so add it with: git add -f {r['file']}"] if r.get("ignored") else []), "Ask the owner of the rule to review changes to this folder."]


def whatif(r):
    from .gate import plain
    unit = r["unit"]
    out = [f"{r['rule']}: from {plain(['==', r['old']], unit)} to {plain(['==', r['new']], unit)}", ""]
    out += ["Linked code that has to change:" if any(p["change"] for p in r["places"]) else "No linked code has to change."]
    out += [f"  {p['where']}  {p['name']} = {p['now']}" for p in r["places"] if p["change"]]
    for title, rows in (("Functions that use it:", [f"  {x['name']}  {x['where']}" for x in r["functions"]]), ("Tests that reach them:", [f"  {x['name']}  {x['where']}" for x in r["tests"]]),
                        ("Pages and tickets that still say the old number:", [f"  {x['title']}: {x['quote']}" for x in r["pages"]]), ("The same number elsewhere. Look whether it belongs to the rule:", [f"  {x['where']}  {x['text']}" for x in r["maybe"]])):
        if rows:
            out += ["", title, *rows]
    if r["borders"]:
        out += ["", "Values worth testing: "+", ".join(map(str, r["borders"]))+(f" {unit}s" if unit else "")]
    return [*out, "", "This is what AgentNet found. There may be more. Nothing was changed."]


def withdraw(r):
    return [f"Withdrew the rule {r['withdrawn']}. Agents no longer get it. Its page stays connected.", *([f"Removed {r['file']}. Commit the change, so that your team stops using it."] if r.get("file") else [])]


def link(r):
    if "sentences" in r:
        return [*(f"  {x['source']}: {x['quote']}" for x in r["sentences"]), "", f"{many(len(r['sentences'])+r['more'], 'sentence')} with a number and no link yet. Tell your agent: Link our rules to the code."] if r["sentences"] else ["Every sentence with a number is linked, decided or waiting for you."]
    return [f"  {x['status']}" + (f": {x['reason']}" if x.get("reason") else "") for x in r["links"]]


def disconnect(r):
    return [f"Disconnected {r['id']}. Run agentnet sync to remove its pages."]


def agents(r):
    out = [f"  {a['agent']:<16} {a['status']}" + (f". {a['reason']}" if a.get("reason") else "") + (f"\n{' '*19}{' '.join(a['command'])}" if a.get("command") else "") for a in r["agents"]] or ["No agent was found. Install Claude Code, Codex or GitHub Copilot CLI first."]
    if r.get("edit_check"):
        out.append(f"  Check after each edit: {r['edit_check']['status']}, in {r['edit_check']['file']}")
    return [*out, *(["", "Restart your agent in this project, then ask for a change in your own words.", "Its model can read what AgentNet returns: rules, pages and parts of your code."] if "tools" in r else [])]


def notes(r):
    if not r["notes"]:
        return ["There are no notes yet. Add one with: agentnet notes add \"...\" --rule NAME"]
    return [*(f"{n['id']}  {n['text']}\n  About {', '.join(map(str, n['about'].values()))}. By {n['by']}, {n['place']}, {n['status']}" for n in r["notes"]),
            *([f"{r['unreadable_lines']} lines in the notes file could not be read"] if r.get("unreadable_lines") else [])]


def note(r):
    return [f"Note {r['id']}: {r.get('status') or 'saved'}" + (". Commit .agentnet-notes.jsonl to share it." if r.get("place") == "shared" else "")]


def doctor(reports):
    out = []
    for r in reports:
        out.append(("Ready: " if r["ok"] else "Needs attention: ")+r["provider"])
        for c in r["checks"]:
            detail = c["detail"] if isinstance(c["detail"], str) else ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in c["detail"].items())
            out.append(f"  {'ok    ' if c['result'] == 'ok' else 'failed'}  {c['check']}: {detail}")
        quota = r.get("service", {})
        if quota:
            out.append("  service: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in quota.items()))
        if r.get("warning"):
            out.append("  "+r["warning"])
    return out


def choices(r):
    flag = lambda s: " ".join(f"--{k.replace('_', '-')} {json.dumps(str(v)) if ' ' in str(v) else v}" for k, v in s.items())
    return [*(f"  {c['name']}  {c['detail']}\n      {flag(c['settings'])}" for c in r["choices"]), "" if r["complete"] else "The list is long. Some entries are not shown.",
            "Add the line under your choice to the connect command, with a short name after the service."] if r["choices"] else ["The token works, but it cannot see anything to choose from."]


def show(kind, result, indent=None):
    """Sentences on a screen, JSON for a program."""
    if sys.stdout.isatty():
        print("\n".join(globals()[kind](result)).strip("\n"))
    else:
        print(canonical(result) if indent is None else json.dumps(result, indent=indent, ensure_ascii=False))
