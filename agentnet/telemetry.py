"""Allowlist numeric usage from isolated OTLP JSON exports. Never store raw logs."""
import json
import re

from .behavior import unique
from .features import digest
from .ledger import CLAUDE, COPILOT, counter


def attributes(row):
    attrs = {}
    for attr in row.get("attributes",[]):
        name,value = attr["key"],attr["value"]
        if name in attrs or not isinstance(value,dict) or len(value)!=1:
            raise ValueError("Duplicate or malformed OTLP attribute")
        attrs[name] = next(iter(value.values()))
    return attrs


def number(value):
    if isinstance(value,str) and re.fullmatch("[0-9]{1,18}",value):
        value=int(value)
    return counter(value)


def project(raw,client,model):
    if client=="codex":
        from .session import projection
        return projection(raw,model)
    if not raw or len(raw)>32_000_000 or client not in ("claude-code","copilot"):
        raise ValueError("Expected a bounded, per-run OTLP JSON export")
    claude = client=="claude-code"
    resource,scope,records = (("resourceLogs","scopeLogs","logRecords") if claude
                              else ("resourceSpans","scopeSpans","spans"))
    text = raw.decode("utf8")
    try:
        batches = [json.loads(text,object_pairs_hook=unique)]
    except json.JSONDecodeError:
        batches = [json.loads(line,object_pairs_hook=unique) for line in text.splitlines() if line.strip()]
    events = []
    sessions = set()
    for batch in batches:
        for group in batch[resource]:
            for unit in group[scope]:
                for row in unit[records]:
                    a = attributes(row)
                    if claude:
                        name = a.get("event.name") or row.get("eventName") or row.get("body",{}).get("stringValue")
                        if name not in ("api_request","claude_code.api_request"):
                            continue
                        session = a.get("session.id")
                        key = a.get("request_id") or a.get("client_request_id")
                        if not key:
                            stamp = a.get("event.timestamp") or row.get("timeUnixNano")
                            if not stamp or "event.sequence" not in a:
                                raise ValueError("Claude request needs identity or timestamp and sequence")
                            key = [session,stamp,number(a["event.sequence"])]
                        requested = a.get("model")
                        event = dict(id=digest(key),name="claude_code.api_request")
                        keys = CLAUDE
                    else:
                        name = a.get("gen_ai.operation.name") or row.get("name","").split(" ")[0]
                        if name!="invoke_agent" or row.get("parentSpanId","") not in ("","0000000000000000"):
                            continue
                        trace,span = row["traceId"].lower(),row["spanId"].lower()
                        if not (re.fullmatch("[0-9a-f]{32}",trace) and re.fullmatch("[0-9a-f]{16}",span)
                                and int(trace,16) and int(span,16)):
                            raise ValueError("Missing root span identity")
                        requested = a.get("gen_ai.request.model")
                        session = a.get("gen_ai.conversation.id")
                        event = dict(id=digest([trace,span]),name="invoke_agent",root=True)
                        keys = COPILOT
                    if requested!=model or not isinstance(session,str) or not session:
                        raise ValueError("Require the declared model and a per-run client session")
                    sessions.add(digest(session))
                    for field in keys:
                        if field in a:
                            event[field]=number(a[field])
                    if not any(k in event for k in keys):
                        raise ValueError("No supported usage metrics in a selected record")
                    events.append(event)
    if not events or len({e["id"] for e in events})!=len(events):
        raise ValueError("Missing or duplicate usage records")
    return events,sessions
