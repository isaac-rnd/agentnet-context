# Advanced setup

Most people don't need this page. [Set up AgentNet](start.md) covers installing it and connecting your agents.

## Install the VS Code extension

[Download the unsigned VSIX](https://isaac-rnd.github.io/agentnet-context/agentnet-context-1.4.0.vsix). In VS Code run Extensions: Install from VSIX and choose that file. Alternatively run the following command from the download directory.

```sh
code --install-extension agentnet-context-1.4.0.vsix
```

1. Open a trusted Git checkout. If you installed Python yourself, set agentnet.python in user settings to the absolute interpreter path that contains AgentNet. The default is the install.py runtime.
2. Run AgentNet: Index This Project and then AgentNet: Explore Evidence Graph. Highlight an identifier or type a ticket or search phrase. Choose a result to inspect its neighbors.
3. Run AgentNet: Start Background Indexing. Stop it before changing credentials. Reopen an exported view after updates.
4. Run AgentNet: Manage Connector Access to inspect sources, suspend reads or limit access to 15 minutes. The command asks for confirmation before changing access.

5. Run **AgentNet: Check Staged Decisions** to inspect [reviewed cases and the first failing customer](preflight.md).

The extension uses the onboarded private manifest, runs a local Python process and renders a snapshot in a webview. It has no Marketplace dependency. Build the package yourself with python tools/build_extension.py. The release harness exercises command handlers with a simulated editor API, a real installed CLI and Chromium. The [editor integration check](https://github.com/isaac-rnd/agentnet-context/actions/workflows/editor.yml) installs the VSIX and exercises the unpacked package in a separate VS Code development host on Linux.

## Installer options

| Option | What it does |
|---|---|
| `--agents` | Connects every agent it finds |
| `--clients` | Installs what agents need, but connects none |
| `--syntax` | Also reads Java and TypeScript in more detail, for [staged checks](preflight.md) |

The packaged ZIP includes a wheel, which installs offline if you use none of these options. PDF files need an online install.

To install with pip instead, run `python -m pip install ".[mcp,files]"` in the source folder, then `agentnet onboard .` in your project.

## Keep the index up to date

Connected agents read local edits by themselves. Run `agentnet watch --auto --interval 60` if you use connected pages, the VS Code extension or your own scripts. It stays in the foreground. Stop it with Ctrl+C, and use one per project.

In a linked Git worktree, rules come from the main checkout, and so do code excerpts and checks. The agent is told this.

After an edit, the next answer took about 2 seconds on a 1,500-file test project, and 0.03 seconds otherwise.

## Set up an agent by hand

Run `agentnet -p . setup codex` to preview the Codex TOML configuration. For a fresh project use `agentnet -p . blueprint` to discover provisional rules and links. See [repository intelligence](repository.md) for history settings, client tests and shared plans.

From the target checkout export configuration into an unused private directory outside all indexed roots. Omit --scope unless the ticket needs specific scope values.

```sh
agentnet -p . integrate ../agentnet-client-files --scope '{"product":"shop"}'
```

Inspect the files before merging anything into client settings. Client configuration includes local paths. The coding model may receive sensitive source text or rules. Only enable access appropriate to the target model.

- **Claude Code** — Merge the UserPromptSubmit entry from claude-settings.json into project-local .claude/settings.local.json with a POSIX shell. For MCP, use the server configuration in claude-mcp.json. A recognized ticket inside the configured checkout adds bounded evidence to the request. Multiple tickets trigger clarification. Unrelated prompts add nothing. A stale, suspended or unavailable index stops delivery. Exit 2 can block submission, so keep the watcher running or disable the hook while offline.
- **Copilot** — Merge copilot-mcp.json into the local Copilot CLI MCP configuration. Place the reviewed agentnet.agent.md in .github/agents/ for the intended project. Select that agent for the task. Its instructions request routed evidence, clarification and independent tests. Verify the tool was called.
- **VS Code MCP** — Use vscode-mcp.json as the servers configuration. See [client setup and probes](clients.md) for each host.

The generated integration does not start a client or edit its settings. Disable it by removing the corresponding hook, MCP profile and agent file. Keep the interpreter path stable or regenerate the bundle. Consult the [Claude hook reference](https://code.claude.com/docs/en/hooks) and [Copilot custom agent reference](https://docs.github.com/en/copilot/reference/custom-agents-configuration).

## Manage connector access

[Explore the synthetic console](https://isaac-rnd.github.io/agentnet-context/access.html). A real console contains record IDs and reader modes. Keep exports private.

```sh
agentnet -p . access --html ../private-access.html
agentnet -p . access --suspend
agentnet -p . access --lease-minutes 15
```

The last two commands are separate operator actions. Suspension invalidates the local index, cache and receipts. A lease rechecks every source and caps reads and refreshes at the deadline. Use access --resume to remove only the local deadline and resync. Provider authorization and [reader verification](advanced-sources.md#synchronize-a-readers-upstream-access) still apply. A failed sync blocks retrieval. Use -c with the absolute private manifest if project lookup fails.

These controls apply to a single local index. They cannot change upstream access lists, secure the database against its filesystem owner or retract earlier exports. Keep a separate private workspace per delegated reader. Run credentialed synchronization separately from the model-facing MCP process.

## Check the real agent programs

`python tools/check_agents.py` connects the real programs in a temporary home folder and runs a session in each, with a scripted stand-in for the model. It was last run with Claude Code 2.1.358, Codex 0.180.0 and Copilot CLI 1.0.129 on Linux.
