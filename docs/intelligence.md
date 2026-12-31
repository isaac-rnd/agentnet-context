# Follow a rule across services

Express orders need a notification after 45 minutes. The dispatcher waits 60. Which systems and tests might a fix affect? Try this local example from the repository root after [installation](index.md).

```sh
agentnet -c examples/autonomous.json sync
agentnet -c examples/autonomous.json route OPS-12
agentnet -c examples/autonomous.json services repo/dispatch.py
agentnet -c examples/autonomous.json drift OPS-12
```

The last command intentionally exits with code 1. Check the policy quote, file revision and line 2. Change 60 to 45 in a disposable copy of [dispatch.py](../examples/orders/dispatch.py), sync again and rerun drift. A match means the configured comparison agrees. Check standard orders and duplicate notification behavior separately.

## Trace the effect

| From | To | Evidence |
|---|---|---|
| Dispatcher | Alerts worker | Shared literal Python event topic orders.delay.v1 |
| Alerts worker | Delivery pager | Operator-declared contract pager-forward with markers at both endpoints |
| Delivery pager | Delivery test | Possible caller of forward_event |

Use [the example manifest](../examples/autonomous.json) to configure repository aliases and service_links. Each directed link names exact symbol IDs and literal send and receive markers. A marker can be an API route or an event. An unresolved endpoint or missing marker puts its zero-based link index in unresolved_links. Verify routing and deployment separately. A matching string alone cannot establish a live dependency.

Paths follow possible effects from a changed symbol to callers, readers of configuration, downstream subscribers and declared consumers. The walk stops at six hops, 200 nodes or 64 neighbors per node. Check incomplete_walk and truncated. A missing path gives no guarantee of isolation. The MCP tool service_impact requires the current snapshot.

## Warm the next read

```sh
agentnet -c examples/autonomous.json prefetch OPS-12
agentnet -c examples/autonomous.json route OPS-12
```

Prefetch warms up to two likely follow-ups using the standard inspection budget of 3,000 units or impact budget of 1,500. A lone symbol predicts inspection and impact. A multi-result task predicts the top two code or test inspections. Ambiguity and insufficient context stop speculation. These local reads run synchronously and can increase first-call latency. They make no model call. Cache hits require the same operation, snapshot and budget and repeat freshness checks.

Setting intelligence to true in a private local manifest also warms reads automatically during route and route_context. Leave it off for one-off searches or delegated workspaces. Use [delta receipts](routing.md) separately to cut response size.

## Learn from completed work

After independent review, use the receipt for the result and the specific code or test ID that helped or misled the agent. Use a unique opaque session label. Record rejected evidence only when the retrieval contributed to the failure.

```sh
agentnet -c examples/autonomous.json feedback RECEIPT 'repo@alerts/worker.py:1#register_alerts' --session trial-1 --outcome accepted
agentnet -c examples/autonomous.json route OPS-12
agentnet -c examples/autonomous.json reset-learning
```

Feedback requires intelligence enabled, the same day, an unexpired receipt and the current index. For longer sessions refresh the lookup and verify the same evidence before grading. The alternative outcome is rejected. Each session contributes once. A vote adjusts the candidate's position by 1.25 ranks, capped at two votes in either direction. Opposing votes cancel. The result includes adaptive when a score affects sorting. The adjustment applies within the visible candidate window for the same ticket or normalized question, route, scope and evidence revision. An exact lookup keeps its original order. Rules, tests and approval status remain independent of votes.

SQLite retains at most 2,048 entries. Only the last 30 calendar days contribute. Entries use fingerprints, which can still be sensitive. A configuration change resets learning on sync. Reset clears votes, cached results and receipts. MCP clients cannot grade their own work.

## Retain a decision

```sh
agentnet -c examples/autonomous.json decisions OPS-12
printf '%s' 'Reserve 15 minutes for delivery.' | agentnet -c examples/autonomous.json record-decision OPS-12 --field alert_time --until 2034-01-01 --output examples/.private-team.json
agentnet -c examples/.private-team.json sync
agentnet -c examples/.private-team.json decisions OPS-12
```

Keep the new manifest beside the original and share it only through an approved private team channel. Treat it as sensitive. The example expiry is exclusive. Use a future date within the rule window. Use the same --scope JSON as the task when recording or retrieving a scoped decision. Notes include the governing owner, policy revision, ticket binding and effective dates. The recorded owner is the policy owner. Authorship and approval require an independent review of the manifest.

Changed tickets, changed rules, ambiguous authority or expiration suppress stale rationale. Expiration does not erase stored text. Remove old entries from the manifest and manage historical copies separately. Qualifying notes appear on the routed ticket and in decision_context. Notes are context only. The [policy review process](workspace.md) governs approval.

## Check drift in CI

Use guards to bind a reviewed, single-number policy quote to one Python if comparison with a variable on the left and a literal integer on the right. The operator and variable mapping are human-reviewed. An unsupported expression, missing symbol or uncertain anchor yields unknown. This check compares syntax and cannot establish the full meaning of a function.

For language-independent checks, pass --base and --candidate from [Behavior Diff](behavior.md) to drift with the reviewed ticket and exact scope. The command compares current candidate observations against every reviewed expectation. The MCP tool rule_drift can access only the observation files supplied at startup.

| Exit | Interpretation |
|---|---|
| 0 | All configured checks matched |
| 1 | At least one discrepancy, possibly alongside unknowns |
| 2 | Invalid input or unavailable index |
| 3 | Missing evidence, unresolved authority or insufficient budget |

Always check truncated and unknown counts and retain independent testing. A service graph, human decision and matching threshold each answer different questions.
