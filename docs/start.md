# Install AgentNet and connect a project

Download the [source archive](https://github.com/isaac-rnd/agentnet-context/archive/refs/heads/main.zip), extract it outside your project, and open a terminal in the extracted folder. Use Python 3.11 or newer with venv, pip and SQLite FTS5, and a trusted Git checkout with at least one commit.

## One command

Replace the example path with your project. For Claude Code, Copilot or filesystem events, include --clients.

```sh
python install.py /path/to/project --clients
```

This creates an isolated Python runtime under ~/.agentnet/runtime/1.4.0 and builds your first index. Source installs fetch build dependencies. The packaged ZIP with a wheel supports offline core installation when you omit --clients. The installer prints the CLI path, interpreter, private manifest and an example query. Add the printed CLI directory to your PATH for the commands below. The installer leaves your shell and client settings unchanged.

If you have already installed AgentNet, run agentnet onboard . in a Git checkout. It finds the project root, creates a private per-project manifest under ~/.agentnet/projects and refreshes its index. Repeated onboarding preserves existing settings. Use a new project path for a new workspace. The supported file types and exclusions are defined in [the scanner](../agentnet/scan.py). Review your tracked files before indexing.

```sh
cd /path/to/project
agentnet -p . status
agentnet -p . route "retry timeout"
agentnet -p . watch --auto --interval 60
```

Replace the query with the printed first_query for a concrete starting point. The last command stays in the foreground. It listens for local file changes with the events extra and periodically reconciles the index. Without that extra it polls. Stop it with Ctrl+C. Use one watcher per manifest. An edit can briefly make an index unavailable until the next successful sync.

Add --syntax to install optional Java and TypeScript preflight support. You can combine --clients and --syntax. When upgrading, reinstall the [matching extension](https://isaac-rnd.github.io/agentnet-context/agentnet-context-1.4.0.vsix), refresh existing manifests and inspect regenerated hooks. [See the focused context guide](verification.md) for what the hook shares with the model.

Try [adaptive context](adaptive.md) to skip obvious file edits, attach scoped policy and follow cross-service effects.

## Add business context

Onboarding indexes tracked code and documentation. It grants no authority to claims in a repository. Add ticket and policy sources to the printed private manifest following [the source guide](connectors.md). Use absolute paths for local records or resolve them relative to the manifest. Review each policy digest, scope, owner and dates. Sync and test the brief before enabling automatic delivery. For a complete synthetic example, [trace a 45-minute decision](intelligence.md).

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

## Connect Claude Code, Codex and Copilot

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

The last two commands are separate operator actions. Suspension invalidates the local index, cache and receipts. A lease rechecks every source and caps reads and refreshes at the deadline. Use access --resume to remove only the local deadline and resync. Provider authorization and [reader verification](connectors.md#synchronize-a-readers-upstream-access) still apply. A failed sync blocks retrieval. Use -c with the absolute private manifest if project lookup fails.

These controls apply to a single local index. They cannot change upstream access lists, secure the database against its filesystem owner or retract earlier exports. Keep a separate private workspace per delegated reader. Run credentialed synchronization separately from the model-facing MCP process.

## Upgrade and troubleshoot

Reinstall, then sync older manifests explicitly with agentnet -c /path/to/manifest.json sync. The -p shortcut applies only to onboarded workspaces. Check that the interpreter contains the optional client dependencies, the repository has a commit and the query refers to a tracked supported file. For a failed permission check, verify the authorized account and grant before refreshing. Avoid embedding credentials in manifests or sharing the local index.
