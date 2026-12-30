# Map a requirement to code and tests

[Explore the live example](https://isaac-rnd.github.io/agentnet-context/links.html). A single ticket contains two independent obligations. Select each symbol and follow the caller to see what the existing test actually checks.

| Requirement | Candidate | Evidence to inspect |
|---|---|---|
| Flag a parcel delay at minute 45 | Java `deliveryOverdue` | The threshold is 60. The test checks minute 61 only. |
| Attempt a failed operation again | TypeScript `exponentialBackoff` | The test calls an imported alias. It checks a delay calculation, leaving the retry behavior unverified. |

## Reproduce the graph

```sh
python -m agentnet -c examples/fulfillment.json sync
python -m agentnet -c examples/fulfillment.json map OPS-24 --budget 3000
python -m agentnet -c examples/fulfillment.json impact repo/web/retry.ts
python -m agentnet -c examples/fulfillment.json graph src/OPS-24 ../links.html --semantic
```

The [manifest](../examples/fulfillment.json) selects the bundled compact encoder. Its training vocabulary includes the example concepts. The example checks the implementation and illustrates the limits of the model. For a new domain, [train on approved terminology or connect a local embedding model](embeddings.md). The default hash provider supports lexical and vector search but cannot run semantic mapping.

## Read a proposed link

The CLI and the read-only MCP tool `map_requirements` accept a configured source ID. They extract up to 16 clauses and compare each embedding against the first indexed segment of every implementation symbol. Results include the quote and source revision. Follow `possible_test_callers` with `inspect_evidence` using the same snapshot.

A proposed `may_implement` link requires a cosine score of at least 0.60 and a lead of at least 0.08 over the runner-up when present. A close tie is marked ambiguous. A weak match or an unknown vocabulary yields below_threshold. These are preview heuristics. A cosine score is not a probability. Check `more_clauses` and `truncated` before drawing conclusions.

Graph-mode briefs also consider clauses from the ticket and up to three applicable policy sources. Proposals are separate from stored reference edges. They cannot approve a policy or establish a verified implementation path. Try `brief OPS-24` to see why the example still asks for clarification without an approved policy. The optional HTML export includes the proposed links and source excerpts. Store it privately.

## Dependency boundaries

Java support covers simple calls in a class and static methods reached through explicit class imports, same-package class names or explicit static imports. The resolver assumes the class name matches the file. TypeScript supports named relative imports, aliases, exported functions and parenthesized const arrows. A .js specifier may resolve to .ts or .tsx. Lookups stay within a checkout and skip duplicate targets and overloaded methods.

The scanner skips comments and quoted strings and balances delimiters. It does not compile projects, implement full scope analysis or follow Java virtual dispatch, package re-exports, TypeScript path aliases, decorators or dynamic imports. Unsupported syntax can omit or misidentify a dependency. Verify the call and run the relevant tests.
