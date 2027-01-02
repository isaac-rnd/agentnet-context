# Retrieve only what the next step needs

Use route for a new task. Keep the returned receipt beside the evidence you actually received. Use the previous receipt on a follow-up only when those rows are still in context. Plain brief, search and inspect remain available.

```sh
python -m agentnet -c examples/business.json sync
python -m agentnet -c examples/business.json route "Implement RET-42" --scope '{"product":"shop"}' --metrics
python -m agentnet -c examples/business.json route "Implement RET-42" --scope '{"product":"shop"}' --since PREVIOUS_RECEIPT --metrics
python -m agentnet -c examples/business.json route return_allowed
python -m agentnet -c examples/business.json route "who calls return_allowed"
```

## Read the route

| Input | Strategy |
|---|---|
| One configured ticket ID in a request | Resolve scope and policy. Include reviewed examples when the ticket has a table. |
| Multiple ticket IDs | Ask which ticket controls the change. |
| Indexed ID or symbol name | Direct lookup, with at most eight same-name hits. |
| Dependency question naming one symbol | Follow its bounded impact graph. |
| Other recognized dependency terms | Search using lexical, vector and graph signals. |
| Other multiword query with a neural encoder | Fuse lexical and vector rankings. |
| Remaining text | Use lexical retrieval. |

This deterministic English heuristic makes no additional language-model call. Use search with an explicit mode when the heuristic picks poorly. A symbol lookup provides discovery evidence only. Include the ticket ID to check business authority.

## Ask one question

```sh
python -m agentnet -c examples/conflict.json sync
python -m agentnet -c examples/conflict.json route OPS-12
```

For this example, ask whether the obligation applies at 45 minutes or can wait until 60. The response cites both policy owners, revisions, lines and quotations. Missing scope takes priority. Other cases may need a decision on an unresolved example or manual policy review. Supported contradictions use matching English obligation patterns and comparable time units. Arbitrary prose, unstated exclusions and legal interpretation are outside the detector. A question never approves an answer. Stop on clarify or incomplete and use the [review process](behavior.md) for new decisions.

## Apply a delta

The MCP tool route_context accepts query, scope, budget and optional since. Responses carry a fresh snapshot. Use its current rules and status. If delivery is full, replace the old response. For delta, confirm that since equals the receipt you hold.

1. Start an empty evidence array. For each pair in reuse, copy the prior row at the second index to the new position at the first index. Indexes start at zero.
2. Place each new evidence row at its corresponding positions index. Discard old rows listed in dropped. A dropped index may indicate replacement, removal or a ranking change.
3. When reuse_examples is true, retain examples and example_columns from the reconstructed prior response. Otherwise use the new values. Use only current metadata and the new receipt for the next turn.

See [the reconstruction example](../tools/eval_routing.py). A truncated response covers only the visible result window. If a handle or earlier evidence is missing after compaction, omit since. A tight budget can omit the receipt or return incomplete. Never use partial material as proof.

Receipts contain fingerprints and expire within 15 minutes. The local index retains at most 256. Exact query, configuration, scope, route and budget must match. A delegated or remote refresh resets reuse. Freshness and grants are checked on each request. The client must discard old context after revocation. AgentNet cannot retract a client’s earlier copy.

## Repeated reads

Passing a receipt for an identical result can return repeated and a reuse hint. The MCP process also tracks up to 64 recent request and response fingerprints. When there is room, a repeated request gets a hint. Ordinary reads still return their evidence. An explicit receipt is required to omit rows. This observes AgentNet calls only. Other tools and client-native file reads are outside its visibility.

## What was measured

On RET-42, the [scripted replay](routing.json) reconstructed the ticket, current rules, all nine examples and evidence after an unchanged read, an edit and a removal. The unchanged response used about 807 local units with a receipt versus 1,570 for another full routed read. The edit sent one evidence row. Receipts, snapshots and dates can slightly affect counts. The full routed response includes bookkeeping, so prefer a plain brief for a single read when the strategy is already known.

| Method | First place | Top ten | Total local units |
|---|---:|---:|---:|
| Lexical | 14/24 | 18/24 | 140,706 |
| Flat hybrid | 13/24 | 19/24 | 141,157 |
| Graph | 18/24 | 22/24 | 140,687 |
| Routed | 16/24 | 18/24 | 108,009 |

The 24 definition questions cover Flask, Jinja2 and pytest source distributions. The original 12 are joined by six new prose questions and six exact identifiers. Direct identifier routing drove most of the reduction. Graph search found the most targets. Before version 1.5 it found 18 and ranked 13 first. All modes used a 6,000-unit ceiling with the default hash encoder. The test checks file, line and function name. It measures response size and lookup rank only. The set is small and author-selected. There are no live client costs or patch acceptance measurements here.

```sh
python tools/eval_routing.py
python tools/eval_routing.py /path/to/archives
```

The first command needs only the checkout. The second adds the [three pinned archives](comparison.md#local-retrieval-on-upstream-source). Use the [usage ledger](ledger.md) for actual paid comparisons.
