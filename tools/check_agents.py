"""Connect the real Claude Code, Codex and Copilot programs and run one session in each.

A scripted stand-in replaces the model, so this needs no account and uses no quota. It proves that each
program starts AgentNet, offers its tools and hands the approved rule to the model. It does not show
that a real model chooses to call AgentNet. Everything happens in a temporary home folder.
"""
import argparse
from contextlib import closing
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

SOURCE = Path(__file__).resolve().parents[1]
QUESTION = "Customers hear about late express orders too late"
CODE = "def signal_delay(bus, order, minutes):\n    if order.express and minutes >= 60:\n        bus.publish('orders.delay.v1', order.id)\n"
PAGE = "# Delivery alerts\n\n## Express orders\n\nExpress orders must alert at 45 minutes of delay.\n\nOwner: Operations\n"
RUN = {
    "claude": lambda url: (["claude", "-p", QUESTION, "--allowedTools", "mcp__agentnet"],
                           dict(ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="scripted", DISABLE_TELEMETRY="1",
                                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")),
    "codex": lambda url: (["codex", "exec", "-c", "model_provider=scripted", "-c",
                           f'model_providers.scripted={{name="scripted",base_url="{url}/v1",wire_api="responses",env_key="SCRIPTED"}}',
                           "-m", "scripted", QUESTION], dict(SCRIPTED="x")),
    "copilot": lambda url: (["copilot", "-p", QUESTION, "--allow-tool=agentnet"],
                            dict(COPILOT_PROVIDER_BASE_URL=url+"/v1", COPILOT_MODEL="scripted", COPILOT_OFFLINE="true")),
}


def events(path, step, arguments):
    """Server-sent events for a tool call, or for the closing text when arguments is None."""
    if path.startswith("/v1/messages"):
        block = (dict(type="tool_use", id=f"toolu_{step}", name="mcp__agentnet__adaptive_context", input={}) if arguments else dict(type="text", text=""))
        delta = dict(type="input_json_delta", partial_json=arguments) if arguments else dict(type="text_delta", text="done")
        rows = [dict(type="message_start", message=dict(id=f"msg_{step}", type="message", role="assistant", model="scripted", content=[],
                                                       stop_reason=None, stop_sequence=None, usage=dict(input_tokens=1, output_tokens=1))),
                dict(type="content_block_start", index=0, content_block=block), dict(type="content_block_delta", index=0, delta=delta),
                dict(type="content_block_stop", index=0),
                dict(type="message_delta", delta=dict(stop_reason="tool_use" if arguments else "end_turn", stop_sequence=None), usage=dict(output_tokens=1)),
                dict(type="message_stop")]
        return "".join(f"event: {r['type']}\ndata: {json.dumps(r)}\n\n" for r in rows)
    if path.startswith("/v1/responses"):
        item = (dict(type="function_call", id=f"fc_{step}", call_id=f"call_{step}", namespace="mcp__agentnet", name="adaptive_context", arguments=arguments)
                if arguments else dict(type="message", id=f"msg_{step}", role="assistant", content=[dict(type="output_text", text="done", annotations=[])]))
        rows = [dict(type="response.created", response=dict(id=f"resp_{step}")), dict(type="response.output_item.done", output_index=0, item=item),
                dict(type="response.completed", response=dict(id=f"resp_{step}", usage=dict(input_tokens=1, output_tokens=1, total_tokens=2)))]
        return "".join(f"event: {r['type']}\ndata: {json.dumps(r)}\n\n" for r in rows)
    delta = (dict(role="assistant", tool_calls=[dict(index=0, id=f"call_{step}", type="function", function=dict(name="agentnet-adaptive_context", arguments=arguments))])
             if arguments else dict(role="assistant", content="done"))
    base = dict(id=f"chat_{step}", object="chat.completion.chunk", created=1, model="scripted")
    rows = [dict(base, choices=[dict(index=0, delta=delta, finish_reason=None)]),
            dict(base, choices=[dict(index=0, delta={}, finish_reason="tool_calls" if arguments else "stop")],
                 usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2))]
    return "".join(f"data: {json.dumps(r)}\n\n" for r in rows)+"data: [DONE]\n\n"


def packets(body):
    """Every AgentNet answer inside a request, wherever this agent puts tool results."""
    found = []

    def visit(value):
        if isinstance(value, dict):
            for v in value.values():
                visit(v)
        elif isinstance(value, list):
            for v in value:
                visit(v)
        elif isinstance(value, str) and '"snapshot"' in value and '"mode"' in value:
            try:
                data, _ = json.JSONDecoder().raw_decode(value[value.index("{"):])
            except ValueError:
                return
            if isinstance(data, dict):
                found.append(data) if "mode" in data else visit(data)
    visit(body)
    return found


class Model:
    def __init__(self, project):
        self.answers, self.guided, self.calls, self.requests = [], False, 0, []
        model = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, body, kind):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(b'{"object":"list","data":[],"models":[]}', "application/json")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                text = json.dumps(body)
                model.requests.append(text)
                if "count_tokens" in self.path:
                    return self.reply(b'{"input_tokens":1}', "application/json")
                if QUESTION not in text or "adaptive_context" not in text:
                    return self.reply(events(self.path, 9, None).encode(), "text/event-stream")
                model.guided |= "call adaptive_context once" in text or "Call this first when" in text
                model.answers = packets(body) or model.answers
                seen = len(packets(body))
                if seen == 1:
                    # The stand-in for the agent's own edit, in the same session.
                    (project/"dispatch.py").write_text(CODE.replace("60", "45"))
                model.calls += 1
                ask = json.dumps(dict(task=QUESTION)) if seen < 2 and model.calls < 4 else None
                self.reply(events(self.path, model.calls, ask).encode(), "text/event-stream")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        Thread(target=self.server.serve_forever, daemon=True).start()


APPROVE = """
import json, sys
from agentnet.review import Session
from agentnet.store import sync
from agentnet import notes
path = sys.argv[1]
session = Session(path, "Maya Okafor")
card = next(iter(session.cards.values()))
session.decide(dict(id=card["id"], action="approve", field="alert_time", owner="Operations", targets=["repo/dispatch.py#signal_delay"],
                    tickets=[], check=0, until=sys.argv[2], **{"from": sys.argv[3]}))
sync(path)
notes.add(path, "The courier needs 15 minutes to reroute a van.", "Maya Okafor", rule="alert_time")
"""


def check(client):
    if not shutil.which(client):
        return dict(agent=client, status="not_installed")
    with TemporaryDirectory() as tmp:
        home, project, other = (Path(tmp)/n for n in ("home", "shop", "other"))
        env = dict({k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "SYSTEMROOT")}, HOME=str(home), TERM="dumb",
                   PYTHONPATH=str(SOURCE), PYTHONDONTWRITEBYTECODE="1")
        for folder in (home, project, other):
            folder.mkdir()
        run = lambda args, cwd=project, **more: subprocess.run(args, cwd=cwd, env=dict(env, **more), stdin=subprocess.DEVNULL,
                                                               capture_output=True, text=True, timeout=100)
        (project/"dispatch.py").write_text(CODE)
        for folder in (project, other):
            (folder/"README.md").write_text("Shop\n")
            for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "start"]):
                run(["git", *args], folder).check_returncode()
        agentnet = [sys.executable, "-m", "agentnet"]
        # Another server must survive untouched.
        run([client, "mcp", "add", "neighbour", "--", "true"]).check_returncode()
        added = run([*agentnet, "agents", "add", client])
        if added.returncode:
            return dict(agent=client, status="setup_failed", detail=(added.stdout+added.stderr)[-400:])
        again = json.loads(run([*agentnet, "agents", "add", client]).stdout)["agents"][0]["status"]
        manifest = next(home.glob(".agentnet/projects/*/agentnet.json"))
        document = json.loads(manifest.read_text())
        (manifest.parent/"sla.md").write_text(PAGE)
        document["sources"] = [dict(id="SLA-3", kind="policy", path="sla.md")]
        manifest.write_text(json.dumps(document))
        run([*agentnet, "-p", ".", "sync"]).check_returncode()
        today = date.today()
        run([sys.executable, "-c", APPROVE, str(manifest), str(today+timedelta(365)), str(today)]).check_returncode()
        model = Model(project)
        command, extra = RUN[client](model.url)
        session = run(command, **extra)
        first, second = (model.answers+[{}, {}])[:2]
        state = lambda p: (p.get("context", {}).get("checks") or [{}])[0].get("status")
        elsewhere = Model(other)
        command, extra = RUN[client](elsewhere.url)
        run(command, other, **extra)
        checks = dict(rule_reached_model="45 minutes" in json.dumps(first.get("prefix", {})), found_drift=state(first) == "drift",
                      team_note_reached_model="reroute a van" in json.dumps(first.get("context", {}).get("team_notes", {})), sees_edit_in_same_session=state(second) == "match", told_when_to_use=model.guided, repeat_is_safe=again == "already connected",
                      silent_in_other_projects=bool(elsewhere.requests) and not any("adaptive_context" in r for r in elsewhere.requests))
        removed = json.loads(run([*agentnet, "agents", "remove", client]).stdout)["agents"][0]["status"]
        listed = run([client, "mcp", "list"])
        checks["removed_cleanly"] = removed == "removed" and "agentnet" not in listed.stdout and "neighbour" in listed.stdout
        version = run([client, "--version"]).stdout.strip().splitlines()[0]
        result = dict(agent=client, version=version, status="passed" if all(checks.values()) else "failed", **checks)
        if result["status"] == "failed":
            result["detail"] = (session.stdout+session.stderr)[-600:]
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agents", nargs="*", default=list(RUN))
    results = [check(c) for c in parser.parse_args().agents]
    print(json.dumps(results, indent=2))
    sys.exit(0 if all(r["status"] == "passed" for r in results) else 3)
