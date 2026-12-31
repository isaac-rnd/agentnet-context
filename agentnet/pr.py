"""Render a local PR summary without paths, source quotes or input values."""
from contextlib import closing
from datetime import date

from .behavior import evaluate
from .store import config, connect, require_fresh

OUTCOMES = ("unexpected_change","missed_change","existing_violation","unknown","intended_change","preserved")


def render(path,ticket,scope,base,candidate,ledger=None,pair=None,private=False):
    from .ledger import report
    if bool(ledger)!=bool(pair):
        raise ValueError("Supply a ledger and a matching pair together")
    usage = report(ledger, pair=pair) if ledger else None
    result=evaluate(path,ticket,scope,base,candidate)
    body=markdown(result,usage,private)
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        if result["snapshot"]!=require_fresh(db,config(path))["snapshot"] or result["as_of"]!=date.today().isoformat():
            raise ValueError("The workspace changed. Regenerate the report.")
    return result["status"],body


def markdown(result,usage=None,private=False):
    status=result["status"]
    lines=["# Business checks · "+status.upper(),"",
           "Review date "+result["as_of"]+" · Table "+result["review"][:12],
           "", "Base snapshot "+result.get("base_snapshot","unverified")+" · Candidate index "+result["snapshot"],""]
    if "cases" not in result:
        lines += ["**Unknown** — The observations did not match this comparison. Regenerate both plans.", ""]
    else:
        counts=result["counts"]
        lines += ["| Outcome | Cases |","|---|---:|"]
        for key in OUTCOMES:
            lines.append("| "+key.replace("_"," ").capitalize()+" | "+str(counts.get(key,0))+" |")
        lines.append("")
        if private:
            lines+=["## Private case IDs","","| Case | Outcome |","|---|---|"]
            for r in result["cases"]:
                lines.append("| `"+r["id"]+"` | "+r["outcome"].replace("_"," ")+" |")
            lines.append("")
        if status=="fail":
            lines.append("Investigate the observed violations before accepting this change.")
        elif status=="unknown":
            lines.append("Collect missing or unstable observations before accepting this change.")
        else:
            lines.append("All supplied examples match. Retain the independent acceptance suite.")
        lines.append("")
    lines+=["## Usage",""]
    if usage:
        row=usage["selected_run"]
        lines+=["Operator-associated AgentNet run"+(" · synthetic example" if usage["synthetic"] else ""),
                "",f"Tool calls {row['tool_calls']} · Retries {row['retries']} · Review seconds {row['review_seconds']}",
                "", "Reported run spend excluding setup · "+("USD "+row["paid"] if row["paid"] is not None else "unknown"),
                "", "The ledger does not independently link this run to the patch.",""]
    else:
        lines+=["No usage attributed to this change.",""]
    lines+=["## Reproduce locally","","Use the private manifest, ticket, scope and observation files for this review.",
            "", "```sh",'agentnet -c "$MANIFEST" compare "$TICKET" --scope "$SCOPE" --base "$BASE" --candidate "$CANDIDATE"',
            "```","","Results cover only supplied observations. Runner identity and execution are unverified."]
    return "\n".join(lines)+"\n"
