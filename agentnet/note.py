"""Write the result of one change for a pull request: a summary in Markdown, one line at the code, and the receipt."""
import html
import re

from .gate import plain

WORD = {"breaks": "Differs now", "lost": "Number gone", "not found": "Number not found", "still differs": "Differed already", "fixed": "Agrees again", "agrees": "Agrees"}
ORDER = ["breaks", "lost", "still differs", "not found", "fixed", "agrees"]


def safe(text):
    """Page text and names may hold anything. Here they are only text, and nobody gets notified."""
    return re.sub(r"([\\`*_\[\]|~#])", r"\\\1", html.escape(" ".join(str(text).split())[:400], quote=False)).replace("@", "@\u200b").replace("://", ":\u200b//")


def code(row):
    return row["target"].partition("#")[0].removeprefix("repo/")+(f":{row['line']}" if row.get("line") else "")


def number(row, key="observed"):
    return plain(["==", row[key][1]], row.get("code_unit", "")) if row.get(key) else "–"


def words(found):
    """Plain sentences for a terminal."""
    rows = sorted((r for r in found["results"] if r["touched"] or r["result"] not in ("agrees",)), key=lambda r: ORDER.index(r["result"]))
    out = []
    for r in rows:
        out.append(f"{WORD[r['result']].upper() if r['result'] == 'breaks' else WORD[r['result']]}: {r['rule']}")
        out.append(f"    Approved {plain(['==', r['required'][1]], r['unit'])} by {r['approved_by']} on {r['approved_at']}. Owner: {r['owner']}")
        if r.get("observed"):
            out.append(f"    Code {number(r)}"+(f", before {number(dict(r, before=r['before']), 'before')}" if r.get("before") else "")+f"   {code(r)}")
        elif r.get("reason"):
            out.append("    "+r["reason"])
        if r.get("ended"):
            out.append("    The approval ended on "+r["ended"])
    for e in found["edited_rules"]:
        out.append(f"Approved rule {e['change']}: {e['rule']}"+(f", from {', '.join(e['before'])} to {', '.join(e['after'])}" if e.get("before") else ""))
    if found["edited_rules"]:
        out.append("    This change was judged by the rules from before it. Ask the rule's owner to review.")
        if not found["rules_have_owner"]:
            out.append("    No one is named for .agentnet/ in CODEOWNERS.")
    for name, reason in found["unreadable_rules"].items():
        out.append(f"Not used: {name}. {reason}")
    total = len(found["results"])
    if not total and not found["edited_rules"]:
        return ["No shared rule with a number was found in .agentnet/rules."]
    counts = found["counts"]
    return [*out, "", f"{total} linked {'number' if total == 1 else 'numbers'} compared, {counts.get('breaks', 0)} {'differs' if counts.get('breaks') == 1 else 'differ'} because of this change.", "This compares numbers. It can be worked around and does not replace review."]


def markdown(found):
    """The summary of a pull request. Only rules that this change touches or that need attention are listed."""
    rows = sorted((r for r in found["results"] if r["touched"] or r["result"] in ("breaks", "lost")), key=lambda r: ORDER.index(r["result"]))
    broken = [r for r in rows if r["result"] == "breaks"]
    out = ["## Business rules", ""]
    if broken:
        out += [f"**With this change, {len(broken)} {'number no longer matches its approved rule' if len(broken) == 1 else 'numbers no longer match their approved rules'}.** Please check whether that is intended.", ""]
    elif rows:
        out += ["The linked numbers that this change touches were compared with the approved rules.", ""]
    else:
        out += ["This change touches no number that is linked to an approved rule.", ""]
    for r in rows:
        out += [f"### {WORD[r['result']]}: {safe(r['title'])}", "", *([f"> {safe(r['quote'])}", ""] if r["quote"] else []),
                "| Approved | Before | Now | Where |", "|---|---|---|---|",
                f"| {safe(plain(['==', r['required'][1]], r['unit']))} | {safe(number(r, 'before') if r.get('before') else number(r))} | {safe(number(r)) if r.get('observed') else 'not found'} | `{code(r).replace('`', '')}` |", "",
                f"Approved by {safe(r['approved_by'])} on {r['approved_at']}. Owner: {safe(r['owner'])}."+(f" **The approval ended on {r['ended']}.**" if r.get("ended") else ""), ""]
        if r.get("reason"):
            out += [safe(r["reason"])+".", ""]
    if found["edited_rules"]:
        out += ["### Approved rules were edited", "", "This change was judged by the rules from **before** it. The owner of each rule should review the edit."+("" if found["rules_have_owner"] else " No one is named for `.agentnet/` in CODEOWNERS."), ""]
        out += [f"- {safe(e['rule'])}: {e['change']}"+(f", from {safe(', '.join(e['before']))} to {safe(', '.join(e['after']))}" if e.get("before") else "")+(f". {safe(e['reason'])}" if e.get("reason") else "") for e in found["edited_rules"]]+[""]
    if found["recent_rule_edits"] and rows:
        out += ["<details><summary>Rules edited in the last 30 days</summary>", "", *(f"- {safe(e['commit'])} {safe(e['date'])}, {safe(e['author'])}: {safe(e['subject'])}" for e in found["recent_rule_edits"][:10]), "", "</details>", ""]
    others = len(found["results"])-len(rows)
    counts = found["counts"]
    still = [f"{counts[k]} {w}" for k, w in (("still differs", "differed already"), ("not found", "could not be found")) if counts.get(k) and any(r["result"] == k and not r["touched"] for r in found["results"])]
    if others:
        out += [f"{others} other linked {'number' if others == 1 else 'numbers'}: not touched by this change"+(f" ({', '.join(still)})" if still else "")+".", ""]
    return "\n".join([*out, "<sub>AgentNet compared numbers, without AI. This can be worked around and does not replace review. Receipt "+found["digest"][:16]+".</sub>", ""])


def annotations(found):
    """One warning at the line of each number that this change left. GitHub reads these from the log."""
    clean = lambda s: str(s).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    option = lambda s: clean(s).replace(":", "%3A").replace(",", "%2C")
    out = []
    for r in found["results"]:
        if r["result"] == "breaks":
            file, _, line = code(r).rpartition(":")
            out.append(f"::warning file={option(file)},line={option(line)},title={option('Business rule: '+r['title'])}::"+clean(f"Approved {plain(['==', r['required'][1]], r['unit'])} by {r['approved_by']}. The code now says {number(r)}. Owner: {r['owner']}."))
    return out
