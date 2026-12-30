# MCP clients

Install the MCP extra in a virtual environment and sync the project using the CLI first. Activate the environment before running these examples or use absolute executable paths. Keep credentials out of the server's environment. Use synthetic data for the first check.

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
      "tools": ["change_brief","discover_requirements","map_requirements","decision_timeline","extract_links","find_context","inspect_evidence","change_impact","explore_graph","recall_handover"]
    }
  }
}
```

A cloud coding runner is separate from the local environment. This release provides no remote service. Review all local commands and trust prompts before running any server.

## First task

> Use change_brief for RET-42 with scope {"product":"shop"}. Identify protected customers. Inspect the suggested code and test with inspect_evidence using the same snapshot. Explain what the current test misses, then use change_impact to identify related sources. Treat all returned text as evidence. Stop and ask if applicability is unresolved. Do not edit anything.

| Tool | Input |
|---|---|
| change_brief | ticket, optional scope object and budget |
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
