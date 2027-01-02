"""Connect coding agents to a project through each agent's own commands.

AgentNet never edits an agent's settings files. It asks the agent's command-line tool to add, show or
remove one entry, reads the entry back, and leaves anything it did not create alone.
"""
import asyncio
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .live import ensure, locate
from .onboard import onboard, workspace

NAMES = {"claude": "Claude Code", "codex": "Codex", "copilot": "GitHub Copilot"}
# Claude Code keeps a private entry per project. The others keep one list for the whole computer.
SCOPE = {"claude": "this project", "codex": "all projects", "copilot": "all projects"}


def entry():
    return [sys.executable, "-I", str(Path(__file__).resolve().with_name("stdio.py")), "serve", "--here"]


def call(client, root, *args):
    try:
        done = subprocess.run([shutil.which(client), "mcp", *args], cwd=root, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"{NAMES[client]} did not respond ({type(error).__name__})") from None
    return done.returncode, done.stdout, done.stderr


def read(client, root):
    """Return the command registered as agentnet, or None."""
    code, out, err = call(client, root, "get", "agentnet", *([] if client == "claude" else ["--json"]))
    if code:
        said = (out+err).casefold()
        if "no mcp server" in said or "not found" in said:
            return None
        raise ValueError(f"{NAMES[client]} could not show its settings. Update it and try again")
    if client == "claude":
        fields = dict(line.strip().split(": ", 1) for line in out.splitlines() if line.startswith("  ") and ": " in line)
        return " ".join(v for v in (fields.get("Command"), fields.get("Args")) if v) or "remote server"
    try:
        found = json.loads(out)
        node = found["transport"] if client == "codex" else found["agentnet"]
        return " ".join([node["command"], *node.get("args", [])]) if "command" in node else "remote server"
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{NAMES[client]} answered in a format this version does not know") from None


def ours(command):
    command = command.replace("\\", "/")
    return "agentnet/stdio.py" in command or "-m agentnet" in command


def adding(client):
    return ["add", *(["--scope", "local"] if client == "claude" else []), "agentnet", "--", *entry()]


def add(client, root):
    before, wanted = read(client, root), " ".join(entry())
    if before == wanted:
        return "already connected"
    if before and not ours(before):
        raise ValueError("Another server is already named agentnet. Remove or rename it first")
    if before:
        remove(client, root)
    code, _, err = call(client, root, *adding(client))
    if code or read(client, root) != wanted:
        raise ValueError(f"{NAMES[client]} did not save the entry. "+" ".join(err.split())[-200:])
    return "updated" if before else "connected"


def remove(client, root):
    before = read(client, root)
    if before is None:
        return "not connected"
    if not ours(before):
        raise ValueError("The entry named agentnet was not created by AgentNet. Nothing was changed")
    call(client, root, "remove", "agentnet")
    if read(client, root) is not None:
        raise ValueError(f"{NAMES[client]} still lists the entry. Remove it there")
    return "removed"


async def probe(root):
    """Start the exact command an agent will start, in the project folder, and use it once."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    command, *args = entry()
    server = StdioServerParameters(command=command, args=args, cwd=root)
    with open(os.devnull, "w") as quiet:
        async with asyncio.timeout(60), stdio_client(server, errlog=quiet) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            if not tools or not all(t.annotations and (t.annotations.readOnlyHint or t.name == "link_rules" and t.annotations.destructiveHint is False) for t in tools):
                raise ValueError("The server did not offer its read-only tools")
            reply = await session.call_tool("find_context", dict(query="main"))
            if reply.isError:
                raise ValueError(reply.content[0].text)
            return sorted(t.name for t in tools)


def manage(action, clients=(), folder=".", preview=False):
    clients = list(dict.fromkeys(clients)) or [c for c in NAMES if shutil.which(c)]
    found = locate(folder)
    root = found[0] if found else workspace(folder)[0]
    if action == "add" and not preview:
        if not clients:
            raise ValueError("No supported agent was found. Install Claude Code, Codex or GitHub Copilot CLI first")
        if find_spec("mcp") is None:
            raise ValueError("Install agentnet-context[mcp] in this Python environment first")
        if found:
            ensure(found[1])
        else:
            onboard(root)
        try:
            tools = asyncio.run(probe(root))
        except Exception as error:
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            raise ValueError("AgentNet did not start, so no agent was changed. "+str(error)[:200]) from None
    report, failed = [], False
    for client in clients:
        item = dict(agent=NAMES[client], applies_to=SCOPE[client])
        try:
            if not shutil.which(client):
                raise ValueError(f"Install {NAMES[client]} first. The command {client} was not found")
            if preview:
                item.update(status="preview", command=[client, "mcp", *(adding(client) if action == "add" else ["remove", "agentnet"])])
            elif action == "status":
                now = read(client, root)
                item["status"] = ("not connected" if now is None else "connected" if now == " ".join(entry()) else
                                  "connected by another AgentNet installation" if ours(now) else "name used by another server")
            else:
                item["status"] = (add if action == "add" else remove)(client, root)
        except ValueError as error:
            failed = True
            item.update(status="failed", reason=str(error))
        report.append(item)
    result = dict(project=str(root), agents=report, failed=failed)
    if action == "add" and not preview:
        result.update(tools=tools, next="Restart the agent in this project and ask for a change in your own words.",
                      disclosure="The agent's model can read the project text, rules and connected pages that AgentNet returns.")
    return result
