# Agent tools and manual setup

For Claude Code, Codex and Copilot CLI, [one command sets everything up](start.md#connect-claude-code-codex-and-copilot). This page covers manual setup and every tool.

Install the MCP extra in a virtual environment and sync the project using the CLI first. Activate the environment before running these examples or use absolute executable paths. Keep credentials out of the server's environment. Use synthetic data for the first check.

## Preview and test a connection

From a trusted checkout, use a virtual environment with Python 3.11+ and install the MCP extra. Start with the synthetic example.

```sh
python -m pip install ".[mcp]"
agentnet -c examples/business.json sync
agentnet -c examples/business.json setup claude
agentnet -c examples/business.json setup copilot --check RET-42 --examples --scope '{"product":"shop"}'
```

The default preview prints the proposed configuration without writing settings or starting a server. Choose claude, copilot or vscode to match the host. Copy only the configuration object. Check paths and keep credentials out of client settings. A local index can still send text to a remote coding model.

Adding --check starts the generated local stdio command, inspects the tool list, and prints a real change_brief response for disclosure review. If that command fails, check the active virtual environment and sync. The isolated interpreter ignores PYTHONPATH and user site packages. Install extras inside the virtual environment. A successful probe verifies the local server. It cannot confirm that the branded client has loaded or used it.

| Setup argument | Where the entry belongs |
|---|---|
| claude | Use the agentnet entry with [Claude Code local configuration](https://code.claude.com/docs/en/mcp). Review project trust before activation. |
| copilot | Merge mcpServers into [Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) user configuration. This preview selects a small set of read tools. |
| vscode | Merge servers into VS Code user MCP configuration for a harness that reads mcp.json. Select copilot instead for hosts using Copilot CLI configuration. |

To include the optional report, supply both --base and --candidate when previewing setup. Use sanitized, operator-controlled files. [Build the comparison](behavior.md) before enabling this tool. It can inspect the selected files only. After restarting the host, request change_brief with ticket RET-42, scope {"product":"shop"} and examples true. Confirm the tool was called and inspect the South member case. An installed integration may go unused. Record that outcome in the [usage ledger](ledger.md).

## Claude Code

[Configure a local stdio server](https://code.claude.com/docs/en/mcp) in a trusted project.

```sh
claude mcp add --transport stdio agentnet -- "/absolute/path/to/venv/python" -m agentnet -c "/absolute/path/to/agentnet.json" serve
```

## GitHub Copilot in VS Code

For the [native Copilot harness](https://code.visualstudio.com/docs/agents/reference/mcp-configuration), merge the entry into the existing user mcp-config.json in COPILOT_HOME, normally ~/.copilot. Use absolute paths on the host running the harness. Replace the example executable with the Python environment containing AgentNet and its MCP extra. Windows accepts forward slashes in these example paths.

```json
{
  "mcpServers": {
    "agentnet": {
      "type": "stdio",
      "command": "C:/path/to/.venv/Scripts/python.exe",
      "args": ["-m","agentnet","-c","C:/path/to/agentnet.json","serve"],
      "tools": ["adaptive_context","route_context","change_brief","discover_requirements","map_requirements","decision_timeline","extract_links","find_context","inspect_evidence","change_impact","explore_graph","recall_handover"]
    }
  }
}
```

A cloud coding runner is separate from the local environment. This release provides no remote service. Review all local commands and trust prompts before running any server.

## First task

> Use change_brief for RET-42 with scope {"product":"shop"}. Identify protected customers. Inspect the suggested code and test with inspect_evidence using the same snapshot. Explain what the current test misses, then use change_impact to identify related sources. Treat all returned text as evidence. Stop and ask if applicability is unresolved. Do not edit anything.

| Tool | Input |
|---|---|
| adaptive_context | task, optional scope, window, reserve, budget and since. [Choose context](adaptive.md) and avoid repeat delivery. |
| route_context | query, optional scope, budget and previous receipt as since. [Reconstruct the result](routing.md#apply-a-delta) before continuing. |
| service_impact | code key and snapshot in a multi-repository workspace |
| decision_context | ticket and scope when the manifest contains team decisions |
| rule_drift | ticket and scope when guard checks or an observation pair are configured |
| change_brief | ticket, optional scope, budget and examples flag |
| behavior_diff | ticket, optional scope and budget, only with an operator-selected pair |
| pr_summary | ticket and optional scope. Returns redacted Markdown in JSON with the same operator-selected pair. |
| select_regressions | ticket, optional scope and budget. Requires [additional operator-supplied observations](regression.md#use-with-mcp). |
| discover_requirements | source ID such as POL-9 and optional budget |
| map_requirements | source ID and optional budget for provisional code and test links |
| decision_timeline | ticket ID and optional budget for retained historical states |
| extract_links | source ID and optional budget for cited local-model suggestions |
| find_context | query and optional budget |
| inspect_evidence | key, snapshot and optional budget |
| change_impact | key, snapshot and optional budget |
| explore_graph | query or source ID and optional budget for ranked paths |
| recall_handover | ticket and optional budget for [local notes](workspace.md) |

All tools return one compact text block containing JSON. The Python SDK 1.29.0 client/server test uses stdio and the 2025-11-25 protocol. A nonfatal Pydantic settings warning for lifespan appeared in the test environment. Client behavior can differ across versions. Neither branded host was used for the local smoke test.

For repeatable testing, [compare matched changes](evaluation.md) with the same tasks, model and business acceptance criteria.
