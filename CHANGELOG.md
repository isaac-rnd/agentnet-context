# Changelog

## 0.3.0 · Developer preview

- Discover quoted requirements from configured records via CLI and MCP. Check active policies for possible conflicting durations and obligations.
- Index multiple Git checkouts and trace possible Python event dependencies. Try the [two-service example](docs/requirements.md).
- Revalidate eligible remote records with ETags and optionally enforce expiring local grants.
- Export an offline interactive graph from one evidence ID. Browse the synthetic example on GitHub Pages.
- Prepare matched local Git checkouts for Claude Code and Copilot trials and [score the results](docs/evaluation.md).
- Keep the scanner and store discoverable when indexing AgentNet itself.
- Publish the guides from Git on each push to main.

### Migrating from 0.2

Reinstall from source and sync once to rebuild. Existing single-root manifests remain valid. Add discover_requirements to a restricted client tool list to enable discovery. Review the [previous guides](https://github.com/isaac-rnd/agentnet-context/tree/ef5b3e7c073ed13d3fe44f8eae199acbbacc04cb/docs) for v0.2.

## 0.2.0 · 30 December 2026

First public developer preview of AgentNet Context.

- New compact encoder, training command and reproducible vocabulary probe. Inference works with the Python standard library.
- Batched local Ollama and llama.cpp adapters, query and document prefixes, response checks and model-aware cache invalidation.
- Stronger static links for Python imports, aliases, shadowed names and literal environment settings. Git file links now include tests and documentation.
- Rank provenance, suggested implementation-to-test and setting paths, and a shipping example with no explicit ticket-to-code link.
- Rule bindings must use lists of configured ticket IDs. A string that formerly allowed a substring match now fails validation.

### Migrating from 0.1

Existing hash and llama.cpp configs retain their defaults. Run sync to rebuild the index. Recheck issuer, scope and digest before approving new source revisions. If your local embedding server returns a single vector without an index, use an endpoint that supports indexed batch responses or configure the Ollama adapter. The command remains agentnet and the distribution remains agentnet-context.

## 0.1.0 · Local prototype

Initial Git and record indexing, scoped business rules, graph and vector retrieval, token budgets and four read-only MCP tools.
