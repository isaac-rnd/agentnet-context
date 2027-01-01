# AgentNet Context

[![Validation](https://github.com/isaac-rnd/agentnet-context/actions/workflows/test.yml/badge.svg)](https://github.com/isaac-rnd/agentnet-context/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)

**Help your coding agent change the right behavior for the right customers.**

A ticket says “handle parcel delay.” The policy says express orders get a notification at 45 minutes. The repository has a function called `delivery_overdue`, an environment setting, and a test that only checks minute 61. AgentNet Context puts those facts in one brief and tells the agent which links still need review.

AgentNet Context is an Apache-2.0, local-first retrieval engine for Claude Code, Codex, GitHub Copilot and other MCP clients. Use the CLI on its own or let the coding agent inspect the evidence on demand. Python 3.11+ and SQLite FTS5 are enough for offline retrieval. The MCP server and training command have optional dependencies.

**v1.4.0** · [Documentation](https://isaac-rnd.github.io/agentnet-context/) · [What's new](CHANGELOG.md) · [Local models](docs/embeddings.md) · [Connectors](docs/connectors.md) · [MCP setup](docs/clients.md)

[Watch the walkthroughs](https://isaac-rnd.github.io/agentnet-context/#walkthroughs) · [Explore the graph](https://isaac-rnd.github.io/agentnet-context/graph.html)

## New in v1.4 · Adaptive Context Intelligence

**The policy says 45 minutes. The code says 60. Which other services are affected?**

One AgentNet tool call surfaced the threshold mismatch and both downstream repositories in our synthetic Codex demo. Try it locally with Python 3.11+ from the source directory.

```sh
python -m agentnet -c examples/autonomous.json sync
python -m agentnet -c examples/autonomous.json assist OPS-12
```

Use the native reader for a simple edit, attach the governing evidence for a ticket, and reuse an unchanged packet on follow-up. The offline three-repository exercise flagged **6 of 6 seeded mismatches** and recognized **3 of 3 matching implementations**.

[See how routing works](docs/adaptive.md) · [Reproduce the checks](tools/eval_adaptive.py) · [Benchmark baseline and target](docs/adaptive.md#cost-target-and-baseline)

**v1.3** · [Plan a change](docs/repository.md) · [Explore the sample dashboard](https://isaac-rnd.github.io/agentnet-context/savings.html)

Run `python tools/demo_blueprint.py` to trace one refund through an HTTP endpoint, database table and notification event. Inspect candidate rules, share a 15-minute plan across clients and see how a moved endpoint invalidates stale context.

**v1.2** · [Find the missing test](https://isaac-rnd.github.io/agentnet-context/verify.html) · [Reproduce the measurements](docs/verification.md)

Run `python tools/demo_verification.py` to compare focused context and challenge 112 reviewed cases with 24 policy variants. Check small Java and TypeScript decisions with the syntax extra. Inspect local Claude Code and Codex sessions without running the recorded commands.

**v1.1** · [Try Patch Preflight](https://isaac-rnd.github.io/agentnet-context/patch.html) · [Set up your own cases](docs/preflight.md)

Which customer gets the wrong result if a developer drops a region check? Run `python tools/demo_preflight.py` to check six staged mistakes in a synthetic shop. AgentNet compares a restricted Python function with reviewed decisions and returns the first failure, a one-input contrast when available and a regression example. No client credentials required.

[Install and onboard](docs/start.md) · [VS Code extension](https://isaac-rnd.github.io/agentnet-context/agentnet-context-1.4.0.vsix) · [Connector console](https://isaac-rnd.github.io/agentnet-context/access.html)

From this source directory, install into a private environment, index your Git project, and connect the coding agents you have installed (Claude Code, Codex, GitHub Copilot CLI). [See what it changes and how to undo it](docs/start.md#connect-claude-code-codex-and-copilot), or leave out --agents.

```sh
python install.py /path/to/project --agents
```

**Guides from v0.9** · [Follow a 45-minute rule across three repositories](docs/intelligence.md) · [Prefetch and feedback](docs/intelligence.md#warm-the-next-read) · [Benchmark Claude Code and Copilot](docs/measurement.md)

**Guides from v0.8** · [Retrieval routing and follow-up context](docs/routing.md) · [Benchmark results](docs/routing.md#what-was-measured) · [Regression selection and PR reports](docs/regression.md)

**Guides from v0.7** · [Try the live demo](https://isaac-rnd.github.io/agentnet-context/changes.html) · [Client setup](docs/clients.md) · [Usage ledger](docs/ledger.md) · [Behavior Diff and reviewed examples](docs/behavior.md) · [Run the two examples](tools/demo_behavior.py)

**Guides from v0.6** · [Interactive dashboard](https://isaac-rnd.github.io/agentnet-context/dashboard.html) · [Incremental connectors](docs/connectors.md#incremental-sharepoint-and-github-reads) · [Graph ranking and handovers](docs/workspace.md) · [Evaluation results](docs/comparison.md)

**Guides from v0.5** · [Tree-sitter, decision history and cited local-model links](docs/decisions.md) · [Background refresh](docs/connectors.md#background-refresh) · [Open-source trials](docs/replay.md)

**Explore** · [Business to code](docs/mapping.md) · [Upstream access checks](docs/connectors.md#synchronize-a-readers-upstream-access) · [Java and TypeScript graph](https://isaac-rnd.github.io/agentnet-context/links.html)

**Guides** · [Interactive graph](https://isaac-rnd.github.io/agentnet-context/graph.html) · [Trace a rule across services](docs/requirements.md) · [Conditional sync and operator grants](docs/connectors.md) · [Measure a task](docs/evaluation.md) · [How to contribute](docs/contributing.md)

On the included two-clause example, mapping and one graph search each located both functions and tests in five calls including inspection. Mapping returned 26.3% fewer AgentNet units. [See the protocol and limits](docs/evaluation.md#compare-returned-context-in-v04) before interpreting the result. Live client costs remain unmeasured.

## Find a regression in one command

```sh
python tools/demo_behavior.py
```

A returns patch passes the original test but changes eligibility for a South member on day 15. A shipping patch delivers the same notification twice. See both failures and corrected runs. The fixtures run locally with Python 3.11+ and SQLite FTS5. [Inspect a case in your browser](https://isaac-rnd.github.io/agentnet-context/changes.html).

## Explore retrieval

```sh
git clone https://github.com/isaac-rnd/agentnet-context.git
cd agentnet-context
python demo.py
```

If you have the ZIP, extract it and run the last command inside the project. On Windows, use `py -3.12` if needed. No API key, model download or running service is required. The demo operates on a temporary copy.

1. **Returns.** Change an approved pilot from North to South without changing the ticket or code. AgentNet stops until the new policy digest is reviewed. A chat suggestion never becomes policy.
2. **Shipping.** Find a function by business terminology, follow an aliased import to its test and identify the setting it reads. Similarity leaves the result marked `unmapped` until a supporting path exists.

| Evidence in the shipping example | What it establishes |
|---|---|
| SHP-8 and approved SLA-2 | Express only. Include minute 45. Preserve standard behavior. |
| parcel delay → delivery_overdue | Learned candidate from the small example vocabulary. |
| test_dispatch_clock → delivery_overdue | A static Python call through an imported alias. |
| delivery_overdue → OVERDUE_MINUTES | A literal configuration read. Actual runtime values still need verification. |

The tool supplies evidence. The coding agent writes the change and runs the tests. Similarity is never a source of policy approval.

## Explore the index

```sh
python -m agentnet -c examples/semantic.json sync
python -m agentnet -c examples/semantic.json brief SHP-8 --as-of 2026-12-30
python -m agentnet -c examples/agentnet.json sync
python -m agentnet -c examples/agentnet.json status
python -m agentnet -c examples/agentnet.json search "return window"
python -m agentnet -c examples/agentnet.json suggest RET-42
python -m agentnet -c examples/agentnet.json brief RET-42 --scope '{"product":"shop"}' --as-of 2026-12-30 --metrics
python -m agentnet -c examples/agentnet.json impact repo/returns.py
```

The JSON example uses Bash or PowerShell 7.3+ quoting. On older Windows PowerShell, use `python demo.py` or pass the JSON through Python. Read the scope from the task and approved context. Omitting it is a useful check that the agent asks for clarification.

For source details, pass a returned evidence ID and its current snapshot. The optional next_in_source field points to the next indexed segment. Use an appropriate budget for long chunks.

```sh
python -m agentnet -c examples/agentnet.json inspect 'repo/returns.py:1#return_allowed' --snapshot REPLACE_WITH_SNAPSHOT
```

## Index your own project

Keep a **private operator directory outside the repository**. Use only trusted repositories and sources you are permitted to store and share with the chosen agent. Start with a Git repository that has at least one commit.

```sh
python -m agentnet -c ../agentnet-private/project.json init /absolute/path/to/repository
python -m agentnet -c ../agentnet-private/project.json sync
python -m agentnet -c ../agentnet-private/project.json search "retry timeout"
```

The new project can search code and Markdown immediately. Add records and reviewed rules to the config to enable ticket briefs. See [business knowledge and connectors](docs/connectors.md). A Git project uses tracked working-tree files and selected commit subjects, including uncommitted edits to tracked files. Untracked source files are excluded. Explicitly configured records are independent of Git. Folder mode is opt-in for small trusted directories.

## How to use a result

| Status | Recommended action |
|---|---|
| inspect | Read cited symbols, confirm relevant tests, then implement and verify. |
| unmapped | There is a governing rule but no direct graph path to a symbol. Search more widely. |
| clarify | Resolve missing scope, expired evidence or a conflicting rule. |
| incomplete | Increase the budget or split an oversized ticket or policy. |
| provisional | Review the association. Suggestions cannot approve themselves. |
| review | Inspect possible downstream effects. A symbol reference cannot prove test coverage. |

The search and inspection tools serve **data**. The coding client remains responsible for generation and verification. An MCP error or a missing graph path cannot establish that an edit is safe. When truncated is true, inspect sources or increase the budget.

## Install and integrate

Install from the cloned source in a virtual environment. The separately packaged ZIP includes an offline wheel in dist.

```sh
python -m pip install .
agentnet --version
```

For MCP, install the extra in an isolated environment with access to your approved Python package source. The SDK is pinned to the version used during the smoke test. Its transitive packages are not bundled.

```sh
python -m pip install ".[mcp]"
agentnet -c /absolute/path/to/project.json serve
```

The server waits for an MCP client on stdin. Use [the client guide](docs/clients.md) for Claude Code and Copilot. Run sync first. There is no MCP operation for approving a rule, changing files, issuing arbitrary queries or fetching a caller-supplied URL.

## What is implemented

- Hybrid graph retrieval over SQLite FTS5 BM25, signed feature vectors, reciprocal rank fusion and bounded reference paths. Flat and lexical controls use the same approved policy resolver.
- Per-vector symmetric int8 quantization with scale and norm. An optional in-process contrastive encoder with a 176-term demo vocabulary, batched Ollama and llama.cpp adapters, and model tokenization over loopback. The default tokenizer uses a small deterministic vocabulary with byte fallback.
- Working-tree change detection, incremental extraction, persistent vectors, snapshot-scoped memory and disk result caches, TTL and a polling command.
- Local and remote record adapters for GitHub, Jira, Confluence, Bitbucket, GitLab, SharePoint, Guru, Teams and Slack. Remote formats are fixture-tested only.
- An auditable policy registry with effective dates, exact-match scope, owner, field, ticket bindings and reviewed content hashes. Only a human-controlled configuration establishes authority.

See [architecture and limits](docs/architecture.md) for local models, permissions, cache semantics, benchmarks and failure modes. This is a single-user preview. Keep it out of production or shared-tenant deployments.

## Validate and contribute

```sh
python -m unittest discover -v
python tools/eval_brief.py
python tools/eval_retrieval.py
python tools/eval_context.py
python tools/benchmark.py --files 1000 --repeats 5
```

Tests create temporary fixtures and use Git. The vocabulary probe reuses training examples. Treat it as a regression check, not a general-purpose retrieval benchmark. The stdio integration test skips when the MCP package is absent. CI configuration is supplied for Python 3.11–3.13. New connectors should include representative success, missing-access, pagination and deletion cases. Do not contribute real customer content, tokens or private configuration.

AgentNet is the project's working name. It is independent of other projects using similar names. Original code and example records are licensed under [Apache-2.0](LICENSE).
