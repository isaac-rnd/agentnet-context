# Follow the evidence across sessions

Start with the returns example from the [quickstart](index.md). Ask for a ticket or search in plain language.

```sh
agentnet -c examples/agentnet.json sync
agentnet -c examples/agentnet.json explore RET-42
agentnet -c examples/agentnet.json explore "pilot return exclusions" --budget 1800 --metrics
```

Look for the test three hops from RET-42. Its path passes through a change record and a function. The test may exercise the function without checking the business boundary. Read its body with inspect before editing.

## Read the ranking

An exact indexed ID or source key anchors the walk. Free text uses up to four fused lexical and vector results with reciprocal rank weights. AgentNet visits up to 120 nodes within four hops, considering up to 64 edges per node. Each result includes a shortest discovered path in original edge direction.

Personalized PageRank restarts at the seeds with probability 0.15. Isolated mass returns there too. The walk treats edges as bidirectional and gives possible calls more weight than file membership. It stops after 40 iterations or a change below 1e-8 in total absolute score. Deterministic weighted label propagation groups neighbors over up to 12 passes. Group IDs and scores are local to this query, and the output budget may hide low-ranked rows. Use the brief to check policy authority. The regular search ranking remains available separately.

## Leave a private note

In a private copy of the local manifest set `"handovers": true` at the top level, then sync. Keep that manifest and its SQLite directory outside the repository. Run these commands from its directory.

```sh
agentnet sync
printf '%s\n' 'Check day 30 and day 31 for pilot members.' | agentnet remember RET-42
printf '%s\n' 'The test fixture defaults to a nonmember.' | agentnet remember RET-42 --kind lesson
agentnet recall RET-42
agentnet forget RET-42
```

Each ticket holds up to 20 entries of 1,200 characters each. Recall shows newest first. A changed snapshot marks older notes stale. Forget clears every note for the ticket and invalidates cached responses. Disabling handovers or changing the source bindings clears notes on sync. This is logical deletion. Backups or SQLite files can retain old bytes.

Only use non-sensitive notes. The pattern filter is incomplete. Notes are untrusted, excluded from policy and retrieval, and readable by any connected client with recall access. MCP has no note writer. Configurations with remote providers or delegated grants cannot enable this feature.
