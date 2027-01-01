"""Print client configuration locally. No edits to user settings or client launches."""
import asyncio
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import sys

from .store import config


async def probe(command, args, ticket, scope, examples):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=command,args=args)
    async with asyncio.timeout(40), stdio_client(params) as (r,w), ClientSession(r,w) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        if not all(t.annotations and t.annotations.readOnlyHint for t in tools):
            raise ValueError("Unexpected tool capabilities")
        call = await session.call_tool("change_brief",dict(ticket=ticket,scope=scope,examples=examples))
        if call.isError:
            raise ValueError("Could not obtain a brief")
        result = json.loads(call.content[0].text)
        return dict(tool_count=len(tools),response=result)


def setup(path, client, ticket=None, scope=None, examples=False, base=None, candidate=None, reference=None, mutants=None):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError("Use -c with an existing trusted manifest. Run init and sync first.")
    cfg=config(path)
    if bool(base)!=bool(candidate):
        raise ValueError("Specify both observation paths or neither")
    command = sys.executable
    args = ["-I",str(Path(__file__).resolve().with_name("stdio.py")),"-c",str(path),"serve"]
    tools = ["adaptive_context","route_context","change_brief","inspect_evidence","find_context","change_impact"]
    tools.extend(["implementation_plan","resume_plan"])
    if any("target" in t for t in cfg.get("tables", [])):
        tools.append("patch_preflight")
    if cfg.get("repositories"):
        tools.append("service_impact")
    if cfg.get("decision_notes"):
        tools.append("decision_context")
    if cfg.get("guards") or (base and candidate):
        tools.append("rule_drift")
    if bool(reference)!=bool(mutants) or (reference and not base) or len(mutants or [])>128:
        raise ValueError("Add a reference and 1..128 variants alongside the observation pair")
    def observation(file):
        if Path(file).is_symlink() or not Path(file).is_file():
            raise ValueError("Use regular observation files")
        return str(Path(file).resolve())
    if base:
        args.extend(["--base",observation(base),"--candidate",observation(candidate)])
        tools.extend(["behavior_diff","pr_summary"])
    if reference:
        args.extend(["--reference",observation(reference),"--mutants",*map(observation,mutants)])
        tools.append("select_regressions")
    node = dict(type="stdio",command=command,args=args)
    if client=="copilot":
        node["type"]="local"
        node["tools"]=tools
    entry = {"servers" if client=="vscode" else "mcpServers":{"agentnet":node}}
    if client=="codex":
        entry={"mcp_servers":{"agentnet":dict(command=command,args=args,enabled_tools=tools)}}
    destination = {"codex":"Codex MCP configuration (config.toml)","claude":"Claude Code local MCP configuration",
                   "copilot":"~/.copilot/mcp-config.json","vscode":"VS Code MCP user configuration (servers)"}[client]
    binary = "code" if client=="vscode" else client
    installed = find_spec("mcp") is not None
    result = dict(client=client,destination=destination,configuration=entry,
                  client_on_path=bool(shutil.which(binary)),mcp_extra_detected=installed,
                  status="preview",settings_changed=False,
                  disclosure="When enabled, tools may share scoped source text, policy, examples and test observations with your coding model.")
    if client=="codex":
        result["toml"]="[mcp_servers.agentnet]\n"+"".join(
            k+" = "+json.dumps(v,ensure_ascii=False)+"\n" for k,v in entry["mcp_servers"]["agentnet"].items())
    if not installed:
        result["next"]="Install agentnet-context[mcp] in this Python environment."
    if ticket:
        if not installed:
            raise ValueError(result["next"])
        try:
            result["probe"] = asyncio.run(probe(command,args,ticket,scope or {},examples))
        except Exception as exc:
            raise ValueError("Local MCP probe failed. Check the virtual environment, sync, ticket and scope.") from exc
        state = result["probe"]["response"].get("status")
        result["status"] = "local_probe_passed" if state=="inspect" else "review_response"
        result["client_verified"]=False
    return result
