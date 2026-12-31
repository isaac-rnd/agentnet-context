"""Bind isolated telemetry exports to blind patch grades and optional billed charges."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentnet.behavior import read_json
from agentnet.features import digest
from agentnet.ledger import ARMS, amount, summarize
from agentnet.telemetry import project
from tools.audit_trials import blind, patch_bytes, write


def capture(directory):
    trial = read_json(directory/"trial.json")
    if not 2<=len(trial["runs"])<=40 or len(trial["runs"])%2:
        raise ValueError("Use 1..20 matched pairs")
    rows = {}
    sessions,seen = set(),set()
    for r in trial["runs"]:
        name = r["checkout"]
        if (type(r["pair"]) is not int or not 1<=r["pair"]<=20 or
                name!=f'{r["pair"]:02d}-{r["arm"]}' or r["arm"] not in ARMS or name in rows):
            raise ValueError("Invalid or repeated trial arm")
        path = directory/"telemetry"/(name+".jsonl")
        if path.is_symlink() or not path.is_file() or path.stat().st_size>32_000_000:
            raise ValueError("Use bounded regular OTLP files")
        with path.open("rb") as f:
            raw=f.read(32_000_001)
        events,ids=project(raw,trial["client"],trial["model"])
        if sessions.intersection(ids) or any(e["id"] in seen for e in events):
            raise ValueError("Client session or event reused across trial arms")
        sessions.update(ids)
        seen.update(e["id"] for e in events)
        if len(seen)>50000:
            raise ValueError("Split the trial into smaller batches")
        rows[name] = dict(sha256=digest(raw),events=events)
    return dict(trial=digest(trial),rows=rows)


def prepare(directory):
    telemetry=capture(directory)
    audit=blind(directory)
    telemetry["assignment"]=digest(read_json(audit/"assignment.json"))
    write(audit/"usage.json",telemetry)
    return audit/"review"


def measure(directory):
    audit=directory/"audit"
    review=audit/"review"
    assignment=read_json(audit/"assignment.json")
    usage=read_json(audit/"usage.json",limit=32_000_000)
    grades=read_json(review/"grades.json")
    ledger=read_json(directory/"ledger.json",limit=10_000_000)
    billing=read_json(audit/"charges.json")
    if (usage["assignment"]!=digest(assignment) or usage["trial"]!=digest(read_json(directory/"trial.json"))
            or any(assignment[k]!=grades[k] for k in ("task","revision"))
            or any(assignment[k]!=ledger[k] for k in ("client","model"))):
        raise ValueError("Mismatched assignment, trial, model or task")
    operator=billing["operator"].strip().casefold()
    reviewer=grades["reviewer"].strip().casefold()
    if not operator or not reviewer or operator==reviewer or billing["currency"]!="USD":
        raise ValueError("Require distinct reviewer and billing operator labels and USD")
    reviewed={r["label"]:r for r in grades["grades"]}
    costs={r["checkout"]:r["charges"] for r in billing["entries"]}
    runs={(r["pair"],r["arm"]):r for r in ledger["runs"]}
    if any(len(items)!=len(assignment["runs"]) for items in
           (grades["grades"],billing["entries"],ledger["runs"],costs,runs,reviewed,usage["rows"])):
        raise ValueError("Duplicate or incomplete observations")
    # Reproject instead of trusting saved totals. Retain failed and ignored runs.
    if capture(directory)["rows"]!=usage["rows"]:
        raise ValueError("Telemetry changed after blinding")
    for r in assignment["runs"]:
        label,checkout=r["label"],r["checkout"]
        if not re.fullmatch("[a-f0-9]{20}",label):
            raise ValueError("Invalid review ID")
        grade=reviewed.pop(label)
        raw=(review/(label+".patch")).read_bytes()
        if (digest(raw)!=r["patch_sha256"] or digest(raw)!=grade["patch_sha256"]
                or patch_bytes(directory/checkout,assignment["revision"])!=raw or (grade["accepted"] and not raw)):
            raise ValueError("Reject empty patches and review the exact graded checkout")
        row=runs.pop((str(r["pair"]),r["arm"]))
        if row["accepted"] is not None or row["events"]!=[] or row["charges"] is not None:
            raise ValueError("Keep grades, charges and usage in their separate inputs")
        row.update(accepted=grade["accepted"],events=usage["rows"][checkout]["events"],charges=costs.pop(checkout))
    result=summarize(ledger)
    result["revision"]=assignment["revision"]
    result["evidence"]="Operator-supplied telemetry and billing, separate blind grades. Authenticity and completeness unverified."
    if result["client"]=="codex":
        result["model_source"]="Operator declaration. Verify model selection independently."
    result["receipts"]=sum(len(r["charges"] or []) for r in ledger["runs"])
    for arm in ARMS:
        rollup=result[arm]
        n=rollup["accepted"]
        rollup["usage_per_accepted"]={k:amount(round(Decimal(v)/n,10)) if n and v is not None else None
                                       for k,v in rollup["usage"].items()}
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("operation",choices=("blind","report"))
    cli.add_argument("directory",type=Path)
    args=cli.parse_args()
    try:
        if args.operation=="blind":
            print(prepare(args.directory))
        else:
            print(json.dumps(measure(args.directory),indent=2))
    except (ValueError,KeyError,TypeError,AttributeError,OSError,subprocess.SubprocessError,RecursionError):
        cli.error("Check local OTLP files, trial identity, unchanged patches, grades, ledger and receipts.")
