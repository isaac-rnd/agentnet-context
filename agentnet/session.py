"""Content-free replay of a fresh Codex exec or Claude Code JSONL session."""
from decimal import Decimal
import io
import json
import sys
from pathlib import Path

from .behavior import unique
from .features import digest
from .ledger import CODEX, counter

LIMIT=32_000_000
READS={"adaptive_context","change_brief","find_context","inspect_evidence","change_impact","route_context",
       "patch_preflight","rule_drift","service_impact","decision_context","behavior_diff"}
CLAUDE_FIELDS=("input_tokens","output_tokens","cache_read_input_tokens","cache_creation_input_tokens")


class Replay:
    def __init__(self,client,model=None):
        if client not in ("codex","claude-code"):
            raise ValueError("Invalid session client")
        self.client=client
        self.model=model
        self.session=None
        self.phase="new"
        self.seen=set()
        self.last={}
        self.calls=[]
        self.usage={}
        self.estimate=None
        self.repeats=0

    def tool(self,uid,kind,args,read=False):
        if (not isinstance(uid,str) or not uid or uid in self.seen or len(self.calls)>=20000):
            raise ValueError("Duplicate, missing or excessive tool events")
        self.seen.add(uid)
        row=dict(step=len(self.calls)+1,kind=kind)
        if read and isinstance(args,dict):
            key=digest([kind,args])
            if key in self.last:
                row["repeat_of"]=self.last[key]
                self.repeats+=1
            self.last[key]=row["step"]
        else:
            self.last.clear()
        self.calls.append(row)

    def codex(self,event):
        op=event["type"]
        if self.phase=="new" and op=="thread.started":
            self.session=event["thread_id"]
            self.phase="thread"
        elif self.phase=="thread" and op=="turn.started":
            self.phase="running"
        elif self.phase!="running":
            raise ValueError("Use a fresh single-turn Codex run")
        elif op=="item.completed":
            item=event["item"]
            kind=item["type"]
            if kind=="mcp_tool_call" and item.get("server")=="agentnet" and item.get("tool") in READS:
                self.tool(item["id"],item["tool"],item.get("arguments"),item.get("status")=="completed")
            elif kind not in ("agent_message","reasoning","todo_list","plan"):
                self.tool(item["id"],kind if kind in ("command_execution","mcp_tool_call","file_change",
                          "web_search","collab_tool_call") else "other",None)
        elif op=="turn.completed":
            self.finish(event["usage"],CODEX)
        elif op not in ("item.started","item.updated"):
            raise ValueError("Unexpected or failed Codex turn")

    def claude(self,event):
        op=event["type"]
        if self.phase=="new" and op=="system" and event.get("subtype")=="init":
            self.session=event["session_id"]
            self.phase="running"
        elif self.phase!="running" or event.get("session_id",self.session)!=self.session:
            raise ValueError("Use a single Claude session")
        elif op=="assistant":
            for block in event["message"]["content"]:
                if block["type"]!="tool_use":
                    continue
                name=block["name"]
                if name in ("Read","Glob","Grep"):
                    self.tool(block["id"],name,block.get("input"),True)
                elif name.startswith("mcp__agentnet__") and name.removeprefix("mcp__agentnet__") in READS:
                    self.tool(block["id"],name.removeprefix("mcp__agentnet__"),block.get("input"),True)
                else:
                    self.tool(block["id"],name if name in ("Write","Edit","Bash") else "other",None)
        elif op=="result":
            price=event.get("total_cost_usd")
            if price is not None:
                if type(price) not in (int,float) or not 0<=price<10**10:
                    raise ValueError("Invalid reported estimate")
                self.estimate=format(Decimal(str(price)),"f")
            self.finish(event["usage"],CLAUDE_FIELDS)
            if event.get("is_error") or event.get("subtype")!="success":
                self.phase="failed"
        elif op not in ("user","system","stream_event","rate_limit_event","tool_progress","tool_use_summary"):
            raise ValueError("Unexpected Claude event")

    def finish(self,usage,fields):
        if not isinstance(usage,dict) or not {"input_tokens","output_tokens"}<=usage.keys():
            raise ValueError("Missing terminal usage")
        self.usage={k:counter(usage[k]) if k in usage else None for k in fields}
        self.phase="completed"

    def ingest(self,stream,live=False):
        size=0
        while True:
            raw=stream.readline(LIMIT-size+1)
            if not raw:
                break
            size+=len(raw)
            if size>LIMIT:
                raise ValueError("Oversize JSONL")
            if not raw.strip():
                continue
            event=json.loads(raw.decode("utf8"),object_pairs_hook=unique)
            if self.model and event.get("model",self.model)!=self.model:
                raise ValueError("Model mismatch")
            n=len(self.calls)
            (self.codex if self.client=="codex" else self.claude)(event)
            if not isinstance(self.session,str) or not self.session:
                raise ValueError("Missing session identity")
            if live and (n!=len(self.calls) or self.usage):
                print(json.dumps(self.summary()),file=sys.stderr,flush=True)
        if self.phase not in ("completed","failed"):
            raise ValueError("Missing terminal usage")
        return self

    def summary(self):
        return dict(client=self.client,status=self.phase,tool_calls=len(self.calls),
                    repeat_candidates=self.repeats,usage=self.usage,estimated_api_usd=self.estimate,
                    billed_usd=None)

    def result(self):
        return dict(self.summary(),timeline=self.calls,
                    warning="Repeated reads are candidates for review. Usage is client-reported. Billing is separate.")


def replay(source,client,live=False):
    if source=="-":
        return Replay(client).ingest(sys.stdin.buffer,live).result()
    path=Path(source)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>LIMIT:
        raise ValueError("Use a bounded JSONL file")
    with path.open("rb") as stream:
        return Replay(client).ingest(stream,live).result()


def projection(raw,model):
    log=Replay("codex",model).ingest(io.BytesIO(raw))
    session=digest(log.session)
    metrics={k:v for k,v in log.usage.items() if v is not None}
    return [dict(id=session,name="turn.completed",**metrics)],{session}
