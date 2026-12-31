"""Aggregate a local, content-free projection of paired client runs."""
from decimal import Decimal
import re

from .behavior import read_json

ARMS = ("native", "agentnet")
CLAUDE = ("input_tokens","output_tokens","cache_read_tokens","cache_creation_tokens","cost_usd_micros")
CODEX = ("input_tokens","cached_input_tokens","cache_write_input_tokens","output_tokens","reasoning_output_tokens")
COPILOT = ("github.copilot.nano_aiu","gen_ai.usage.input_tokens","gen_ai.usage.output_tokens")


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z0-9_./:@-]{1,128}",value):
        raise ValueError("Use short opaque IDs without spaces")
    return value


def fields(row, required, optional=()):
    if not isinstance(row,dict) or not set(required) <= row.keys() <= set(required) | set(optional):
        raise ValueError("Invalid ledger fields. Import only the documented usage projection.")


def counter(value):
    if type(value) is not int or not 0 <= value < 10**18:
        raise ValueError("Use nonnegative integer counts")
    return value


def usd(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,10})?",value):
        raise ValueError("Use nonnegative decimal strings for USD")
    return Decimal(value)


def amount(value):
    return None if value is None else format(value,"f")


def telemetry(events, client, seen):
    if not isinstance(events,list):
        raise ValueError("Expected a list of usage events")
    keys = {"claude-code":CLAUDE,"codex":CODEX,"copilot":COPILOT}[client]
    selected = []
    for event in events:
        fields(event,["id","name"],keys if client!="copilot" else (*keys,"root","github.copilot.cost"))
        key = identifier(event["id"])
        if key in seen:
            raise ValueError("Duplicate telemetry event")
        seen.add(key)
        for k in keys:
            if k in event:
                counter(event[k])
        if client=="codex":
            if event["name"]!="turn.completed" or not {"input_tokens","output_tokens"}<=event.keys():
                raise ValueError("Use completed Codex usage")
        elif client=="claude-code":
            if event["name"]!="claude_code.api_request":
                raise ValueError("Use Claude Code API request events")
        else:
            if (type(event.get("root")) is not bool or event["name"] not in ("invoke_agent","chat")
                    or event["root"] and event["name"]!="invoke_agent"):
                raise ValueError("Identify Copilot root invoke_agent spans")
            if "github.copilot.cost" in event and type(event["github.copilot.cost"]) not in (int,float):
                raise ValueError("Invalid Copilot multiplier")
            if not event["root"]:
                continue
        selected.append(event)
    return {key:sum(e[key] for e in selected) if selected and all(key in e for e in selected) else None
            for key in keys}


def report(path,*,pair=None):
    return summarize(read_json(path,limit=10_000_000),pair=pair)


def summarize(study,*,pair=None):
    requested_pair = pair
    fields(study,["client","model","setup_usd","runs"],["synthetic"])
    client = study["client"]
    if client not in ("claude-code","codex","copilot") or type(study.get("synthetic",False)) is not bool:
        raise ValueError("Choose claude-code, codex or copilot")
    identifier(study["model"])
    fields(study["setup_usd"],ARMS)
    if not isinstance(study["runs"],list) or not study["runs"]:
        raise ValueError("Provide at least one matched pair")
    pairs, receipts, seen = {}, set(), set()
    for run in study["runs"]:
        fields(run,["pair","arm","accepted","used","tool_calls","retries","review_seconds","charges","events"])
        pair = pairs.setdefault(identifier(run["pair"]),{})
        arm = run["arm"]
        if (arm not in ARMS or arm in pair or type(run["accepted"]) is not bool
                or type(run["used"]) is not bool or arm=="native" and run["used"]):
            raise ValueError("Invalid or repeated arm in pair")
        for k in ("tool_calls","retries","review_seconds"):
            counter(run[k])
        charges = run["charges"]
        total = None
        if charges is not None:
            if not isinstance(charges,list) or not charges:
                raise ValueError("Use null for unavailable billing")
            total = Decimal(0)
            for item in charges:
                fields(item,["receipt","usd"])
                receipt = identifier(item["receipt"])
                if receipt in receipts:
                    raise ValueError("Repeated receipt reference")
                receipts.add(receipt)
                total += usd(item["usd"])
        pair[arm] = dict(run,paid=total,metrics=telemetry(run["events"],client,seen))
    if any(set(p)!=set(ARMS) for p in pairs.values()):
        raise ValueError("Both arms are required for every pair")
    out = dict(client=client,model=study["model"],synthetic=study.get("synthetic",False),pairs=len(pairs),
               only_agentnet=sum(p["agentnet"]["accepted"] and not p["native"]["accepted"] for p in pairs.values()),
               only_native=sum(p["native"]["accepted"] and not p["agentnet"]["accepted"] for p in pairs.values()),
               savings_percent=None,warning="Self-reported outcomes and charges. Estimates and AI units excluded from USD.")
    if requested_pair is not None:
        if requested_pair not in pairs:
            raise ValueError("Unknown ledger pair")
        row=pairs[requested_pair]["agentnet"]
        out["selected_run"]=dict(tool_calls=row["tool_calls"],retries=row["retries"],
                                 review_seconds=row["review_seconds"],paid=amount(row["paid"]))
    rates = {}
    for arm in ARMS:
        rows = [p[arm] for p in pairs.values()]
        accepted = sum(r["accepted"] for r in rows)
        setup = study["setup_usd"][arm]
        allocated = usd(setup) if setup is not None else None
        paid = None
        if allocated is not None and all(r["paid"] is not None for r in rows):
            paid = allocated + sum(r["paid"] for r in rows)
        rates[arm] = paid / accepted if paid is not None and accepted else None
        metrics = {key:sum(r["metrics"][key] for r in rows)
                   if all(r["metrics"][key] is not None for r in rows) else None for key in rows[0]["metrics"]}
        if client=="claude-code":
            value = metrics.pop("cost_usd_micros")
            metrics["estimated_api_usd"] = amount(Decimal(value)/10**6) if value is not None else None
        elif client=="copilot":
            value = metrics.pop("github.copilot.nano_aiu")
            metrics["ai_units"] = amount(Decimal(value)/10**9) if value is not None else None
        out[arm] = dict(accepted=accepted,ignored=sum(not r["used"] for r in rows) if arm=="agentnet" else 0,
                        setup_usd=setup,total_usd=amount(paid),usage=metrics,
                        usd_per_accepted=amount(round(rates[arm],10)) if rates[arm] is not None else None,
                        **{k:sum(r[k] for r in rows) for k in ("tool_calls","retries","review_seconds")})
    if rates["native"] and rates["agentnet"] is not None:
        out["savings_percent"] = float(round((1-rates["agentnet"]/rates["native"])*100,2))
    return out
