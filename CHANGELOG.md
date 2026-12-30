# Changelog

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
