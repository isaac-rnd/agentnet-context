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

For notes that work with connected sources and can be shared, use [team notes](connectors.md#write-a-reason-down-once). The handovers below are an older feature for local projects.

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

## Review a policy in the dashboard

[Open the synthetic dashboard](https://isaac-rnd.github.io/agentnet-context/dashboard.html). Select the change record PR-17, follow the connection to return_allowed and inspect test_standard. Diagnostics shows each ranked path and the number of cached workspace responses at export time. The canvas centers up to nine nodes. Search and the table cover the full export of up to 60 nodes.

The public demo changes North to South to illustrate a policy review. The bundled example keeps North. To exercise the workflow locally, copy the examples folder to a private location, change the region in records/policy.md and run the following from that copy.

```sh
agentnet sync
agentnet dashboard RET-42 review.html
```

Open review.html. Policy review displays the current text, owner, scope, dates, affected tickets and revision hashes. Check them against the authoritative source. A changed, complete, single-section policy can produce a receipt after review. Delegated grants disable receipt generation. No notes, credentials or client sessions are required.

The receipt is unsigned. Use only a receipt you reviewed yourself, saved next to the manifest. Inspect its ticket, source and digest before approving. In this example the approval covers every ticket bound to the selected rule.

```sh
agentnet approve review-POL-9.json --output reviewed.json
agentnet -c reviewed.json sync
agentnet -c reviewed.json brief RET-42 --scope '{"product":"shop"}' --as-of 2026-12-30
```

Approval rechecks the snapshot and exact rule against the local index, then writes a new manifest whose only semantic change is the approved digest. It refuses stale receipts and existing output paths. Keep using the reviewed configuration if the brief is correct. A new manifest has its own index and history.

The HTML is a point-in-time copy containing source excerpts and policy text. It remains readable after permissions expire. Store it privately outside all checkouts, delete it after review and never publish a real export to Pages.
