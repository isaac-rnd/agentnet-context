"""Start one client on one checkout and report what it used. The fake client spends nothing and only tests this tool."""
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

from .world import PACKAGE, edit, home

TOOLS = "Read Edit Write Glob Grep Bash"


def mcp(folder):
    """The server that `agentnet agents add` would register, started inside this private home."""
    env = {k: v for k, v in home(folder).items() if k in ("HOME", "PYTHONPATH", "PATH")}
    return {"mcpServers": {"agentnet": {"command": sys.executable, "args": ["-m", "agentnet", "serve", "--here"], "env": env}}}


def fake(folder, work, task, arm, options):
    """Changes the right value only when the documents can be found, so the report has something to show."""
    if task["family"] == "neutral" or arm in ("docs", "curated"):
        right = True
    elif arm == "agentnet":
        script = "import sys,json;from agentnet.onboard import workspace;from agentnet.adaptive import assist;print(json.dumps(assist(workspace(sys.argv[1])[1],sys.argv[2])))"
        reply = json.loads(subprocess.run([sys.executable, "-c", script, str(work), task["ask"][:900]], env=home(folder), check=True, capture_output=True, timeout=60).stdout)
        found = reply.get("context", {})
        right = bool(reply.get("prefix", {}).get("rules") or found.get("possible_rules") or task["name"] == "warn-with-range")
    else:
        right = False
    edit(work, task["good" if right else "bad"])
    size = {"blind": 1000, "docs": 1400, "curated": 1200, "agentnet": 1100}[arm]
    return dict(stop="done", turns=5, usage=dict(input_uncached=size, cache_read=0, cache_write=0, output=200), usd=size/1e5, synthetic=True, calls=int(arm == "agentnet"))


def claude(folder, work, task, arm, options):
    """Claude Code in print mode with its own empty settings. The cost is the client's estimate, not a bill."""
    settings = Path(folder)/"mcp.json"
    settings.write_text(json.dumps(mcp(folder) if arm == "agentnet" else {"mcpServers": {}}))
    command = ["claude", "-p", task["ask"], "--output-format", "stream-json", "--verbose", "--model", options["model"], "--max-budget-usd", str(options["cap"]), "--max-turns", "40",
               "--strict-mcp-config", "--mcp-config", str(settings), "--allowedTools", TOOLS+(" mcp__agentnet" if arm == "agentnet" else ""), "--disallowedTools", "WebFetch WebSearch Task"]
    env = home(folder, ANTHROPIC_API_KEY=options["key"], CLAUDE_CONFIG_DIR=str(Path(folder)/"home"/"claude"), DISABLE_AUTOUPDATER="1")
    return read_claude(*start(command, folder, work, env, options))


def start(command, folder, work, env, options):
    """`wrap` puts the client in a container. {work} {home} {package} are filled in."""
    if options.get("wrap"):
        places = dict(work=str(work), home=str(Path(folder)/"home"), package=str(PACKAGE/"agentnet"), folder=str(folder))
        command = [part.format(**places) for part in shlex.split(options["wrap"])] + command
    began = time.time()
    raw = Path(folder)/"stream.jsonl"
    with raw.open("wb") as out:
        try:
            code = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, timeout=options.get("minutes", 15)*60).returncode
        except subprocess.TimeoutExpired:
            code = None
    return raw.read_text(encoding="utf8", errors="replace").replace(options["key"], "[key]"), code, time.time()-began


def read_claude(text, code, seconds):
    final, calls = None, 0
    for line in text.split("\n"):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("type") == "result":
            final = row
        for part in (row.get("message") or {}).get("content") or [] if row.get("type") == "assistant" else []:
            calls += isinstance(part, dict) and part.get("type") == "tool_use" and str(part.get("name")).startswith("mcp__agentnet")
    if not final:
        return dict(stop="timeout" if code is None else "client_error", turns=0, usage=None, usd=None, synthetic=False, calls=calls, seconds=round(seconds, 1))
    # modelUsage includes helpers that the plain usage field leaves out.
    models = list((final.get("modelUsage") or {}).values())
    total = lambda a, b: sum(m.get(a, 0) for m in models) if models else (final.get("usage") or {}).get(b, 0)
    return dict(stop="done" if final.get("subtype") == "success" else str(final.get("subtype"))[:40], turns=final.get("num_turns", 0), seconds=round(seconds, 1), synthetic=False, calls=calls,
                usage=dict(input_uncached=total("inputTokens", "input_tokens"), cache_read=total("cacheReadInputTokens", "cache_read_input_tokens"),
                           cache_write=total("cacheCreationInputTokens", "cache_creation_input_tokens"), output=total("outputTokens", "output_tokens")), usd=final.get("total_cost_usd"))


DRIVERS = {"fake": fake, "claude": claude}
