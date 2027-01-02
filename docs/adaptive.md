# Choose context before the first model call

A developer asks why an express alert is late. The answer spans a ticket, a policy, an order publisher and two downstream services. A developer renaming a local variable may only need the file. AgentNet v1.4 gives these requests different paths.

## Follow the 15-minute gap

From the extracted AgentNet source directory, use Python 3.11+ with SQLite FTS5. This example is synthetic and runs without a model account.

```sh
python -m agentnet -c examples/autonomous.json sync
python -m agentnet -c examples/autonomous.json assist OPS-12
python tools/eval_adaptive.py
```

| Field in the response | What to look for |
| --- | --- |
| prefix.rules.alert_time | The operations team approved SLA-3 at 45 minutes for express orders. |
| context.evidence | dispatch.py publishes the event at 60 minutes. |
| context.guard_check | The comparison differs from the reviewed guard. |
| context.impact.downstream | alerts and delivery are possible downstream effects. |

In a live Codex CLI smoke test, one adaptive_context call returned the policy, both thresholds, the drift status and the two downstream aliases. This verifies one integration using synthetic data. The guard checks the numeric condition only. Delivery timing and duplicate notifications need separate tests.

[Explore the event graph](https://isaac-rnd.github.io/agentnet-context/graph.html) or [compare a staged change with 112 reviewed cases](https://isaac-rnd.github.io/agentnet-context/patch.html).

## Decide locally

After [onboarding a checkout](start.md), replace the sample name with a tracked function. Use a terminal or wrapper before sending the task to a coding model.

```sh
agentnet -p . assist "Rename display_title"
agentnet -p . assist "Downstream impact of publish_order" --window 10000 --reserve 4000 --budget 3200
```

| Decision | Action |
| --- | --- |
| bypass | A concrete local edit has a single recognized target. Use the native file reader. No policy has been checked. |
| policy | A configured ticket selects approved rules with matching scope, dates and revision. Inspect the implementation and any guard warnings. |
| impact | Check candidate contracts, affected files and tests. |
| discovery | Review the provisional plan and resolve ambiguity before editing. |
| clarify or incomplete | Stop. Supply the correct ticket, resolve scope or increase the budget. |
| reuse | The previous packet is unchanged and the caller has indicated it still holds the evidence. |

Routing uses English cues, indexed identifiers and detected endpoints. A local edit can still affect behavior. Name the governing ticket explicitly for business changes. Ambiguity, a changed source, a missing scope or an outdated index must never be interpreted as permission to proceed. Sync after edits.

For exact symbols, route_context can supply complete_unit and checkout_path. Use the relative path with your editor. Keep repo/ and repo@alias/ identifiers for graph traversal. Resolve secondary files inside their own checkouts.

## Send evidence once

```sh
python -m agentnet -c examples/autonomous.json assist OPS-12 --prompt
```

The JSON form includes a fingerprint on eligible replies. Pass it to assist --since or the MCP since parameter only when you still have the full packet. AgentNet rechecks permissions and freshness and recalculates the packet before suppressing duplicate delivery. An index refresh invalidates the fingerprint. Omit since for a fresh copy. Existing route receipts and plan handoffs are separate protocols.

The --prompt form emits zero bytes on bypass or reuse. Otherwise it puts stable instructions and scoped policy first, then changing evidence. Place the new task after that text. This layout allows clients with prefix caching to reuse matching bytes. It does not enable a provider feature or guarantee a cache hit. The JSON and prompt forms both honor the supplied cap. The defaults allow up to 2,600 local units for discovery, 4,200 for impact and 5,400 for policy, further limited by window minus reserve. Local units are distinct from provider billing tokens.

Check the exit status before dispatch. Code 0 means a routing result was produced, 3 means clarification or more space is needed, and 2 indicates an error. Empty output after an error is never a bypass.

## Connect an agent

```sh
agentnet -p . integrate ../private-agentnet-client --adaptive
agentnet -p . setup codex
```

Review exports outside the indexed roots. The POSIX Claude Code hook only forwards a recognized ticket ID into retrieval, ignoring unrelated prompts. The Copilot agent profile recommends using the native reader for simple local edits. Codex and other [MCP clients](clients.md) can call adaptive_context with task, scope, window, reserve, budget and since. A tool invocation itself still costs a turn. Use the pre-model CLI or a host hook to avoid that turn. The server cannot prevent an independent client from requesting another read.

## Reproduce the evidence

The bundled synthetic exercise changes three policy thresholds and checks three implementations per threshold across orders, alerts and delivery. It found all six seeded discrepancies, accepted all three exact matches, and suppressed the repeated prompt for all nine retained packets. It also asked for clarification when the policy changed without approval.

For the optional offline routing replay, first install the MCP extra and download the pinned source archives once. The download commands use a new destination directory.

```sh
python -m pip install ".[mcp]"
python tools/fetch_releases.py ../agentnet-archives
python tools/eval_adaptive.py --archives ../agentnet-archives
```

The [30 published task descriptions](../tools/adaptive_tasks.json) cover Humanize 4.11.0, More Itertools 10.5.0 and python-slugify 8.0.4. On these development examples the router chose 13 bypasses, 16 discovery plans and one impact plan. This counts routing choices. No models ran during the replay.

## Cost target and baseline

Our target is at least **20% lower median input-token usage with no loss of patch acceptance** in paired live trials on each supported client. This is a target for evaluation. No cost reduction has been established. The [benchmark](benchmark.md) that can show one is ready to run.

The earlier v1.3 pilot required routing before each change. Both groups passed all 30 scripted tasks. Codex reported 2,675,790 input tokens including cache reads with routing versus 2,147,837 in the control, a 24.6% increase. Seven sessions attempted a graph key as a local path. That finding motivated checkout paths and selective delivery. The earlier tasks were single-file edits with one pair per task. Results do not establish a dollar cost or cross-client effect. Use [paired measurements](measurement.md) with new tasks and separate results for each client.
