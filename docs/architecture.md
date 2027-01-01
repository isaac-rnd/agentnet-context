# Design and validation

## From sources to a change brief

1. An operator runs sync with a trusted config. Git provides tracked paths and the checked-out commit. Selected Markdown, ticket and discussion records arrive through the same ingestion boundary. A failed refresh prevents further reads until a successful sync.
2. Content digests identify changed records. AgentNet parses only new or changed content, updates affected full-text entries and vectors, and rebuilds the reference edges after changes. Every sync reads the selected local bytes and checks remote records. [Conditional requests](advanced-sources.md#conditional-requests) can avoid transferring unchanged bodies.
3. Each node stores its source, content revision, approximate start line, kind and evidence text. Each edge carries the relation and its endpoints. The snapshot fingerprint covers config, HEAD and source contents. Identical rebuilds of the same input reproduce the same identifier. The index serves the current view. Optional [decision history](decisions.md) retains limited local rule and path observations. Archive authorized input revisions separately for historical replay.
4. The agent requests a brief. Approved records must pass both an exact hash check and their authority rules. The engine follows outgoing and incoming links for three hops from the ticket and applicable policy IDs. Each expansion has a 64-edge limit and the walk has a 120-node limit. Impact uses four hops. A separate candidate search uses the ticket plus applicable rules.
5. The graph mode prioritizes linked symbols, tests and changes, then fills remaining space from ranked candidates. Flat mode uses lexical and vector ranks. Lexical mode uses only FTS5. All three run the same approval logic. The client model generates the final response or patch, making the service the retrieval stage of a graph RAG pipeline.

### Evidence quality

Python functions use the standard AST, including explicit module imports, relative imports, simple aliases and direct calls to top-level definitions. Literal os.getenv and os.environ reads can link to unique uppercase config keys. Methods, dynamic dispatch and incomplete modules may have no edge. [Java and TypeScript](mapping.md) use a bounded source scanner and import resolver. Heuristics recognize some JavaScript, Go and Rust declarations. Other supported code, SQL and configuration are searchable as text. References use file content, ticket identifiers, symbol names and possible calls. Duplicate symbol names are intentionally left unresolved. Recent Git subjects that mention configured ticket IDs can lead to the current symbols in a touched file. This weak link does not assert which function changed. Only current indexed paths are followed. Set history to 0 to disable or 1–500 to change depth.

No build, checkout, repository script or test is run while indexing. Line references for chunked and residual text identify the start of the source unit, not each individual line. Large files over 256,000 bytes, binaries, hidden and vendor paths, symlinks, known sensitive filenames and some secret-like patterns are excluded. The scanner is intentionally conservative and can omit legitimate material. It cannot guarantee secret removal. Explicitly selected records have a 120,000-byte local limit. Split policies and ticket summaries to fit one 1,800-character chunk.

## Local vectorization and quantization

The default hash encoder hashes identifier words and character trigrams into 768 signed dimensions, then quantizes each vector by its maximum absolute value divided by 127. Cosine uses integer dot products and stored norms. A vector uses 768 payload bytes compared with 3,072 bytes at float32. That ratio excludes row metadata, full text, the graph, indexes and caches. It does not describe whole-database size. The hash encoder captures lexical similarity and cannot reliably infer synonyms. Nearest-neighbor search scans the vectors. Benchmark an approximate index before assuming this will scale to millions of chunks.

### Optional neural modes

Choose a small bundled encoder, train your own domain vocabulary, or use a loopback Ollama or llama.cpp embedding server. See [the provider guide](embeddings.md). On a missing explicit graph path, the engine can surface two vector-matched symbol candidates and a possible calling test and setting per candidate. Each static hop carries a typed edge. The similarity jump stays provisional. Ranked search hits show one-based BM25 or vector ranks.

The default budget measures the compact response JSON using AgentNet vocabulary pieces with byte fallback. Those units are reproducible, not Claude or Copilot billing units. Model counts require the correct optional tokenizer. Tool framing, system instructions, cached prefixes and generated content add their own costs. The budget preserves governing rules as a unit. If the required material cannot fit, the result signals incomplete. Search may omit lower-ranked evidence. Optional model tokenization can require multiple loopback calls per brief.

## Caching and freshness

SQLite uses WAL, FTS5, indexed edges and one active publishing writer. There is a 64-entry in-memory LRU and a 256-entry persistent result cache. Keys include snapshot, operation, date, scope, mode, budget and request. Results expire after five minutes or the source deadline, whichever comes first. A changed snapshot discards persistent results. A no-change refresh can reuse prior entries until their original deadlines.

Each response checks the config, HEAD, selected files and filesystem metadata. A cache miss also checks before retrieval. These checks cost time proportional to file count. File stamps are a development change detector, not a tamper-proof integrity check. Run sync after edits. A refresh marks the database unavailable before reading sources, so active readers can receive a retryable error. An interrupted refresh requires a successful sync.

## Trust and privacy

Use one private operator directory per user and project. The config controls authority, environment variable names, local paths, inference ports and selected sources. Review it before use. Keep it and .agentnet outside writable agent worktrees. Use OS-level isolation when the client can run shell commands. A model-controlled process with filesystem access can otherwise bypass an MCP restriction.

The index, source text and disk cache are not encrypted by AgentNet. Restrict filesystem access and use encrypted storage where appropriate. To discard local data, stop all clients and remove that project's private .agentnet directory including SQLite sidecars. Deletion from the logical index does not guarantee secure erasure of old storage or backups. No telemetry is sent. A hosted coding assistant may receive any response returned to it.

Only index data approved for the entire effective audience. [Delegated reader checks](advanced-sources.md#synchronize-a-readers-upstream-access) can verify a pinned upstream identity on refresh. The service has no per-client identity, source ACL replication, tenant isolation, destination enforcement or immediate revocation. Remote data can remain readable until the next refresh or freshness deadline. Use synthetic or explicitly authorized sandbox data. Do not expose this server as a shared web service. Verify all source text independently before acting.

## Reproducible performance exercise

The [included measurements](benchmark.json) use a temporary Git repository, 1,000 synthetic billing modules, three shop files, four source records and five repetitions per mode. Each run queries one known ticket with a 1,200-unit budget. The first call uses an empty result cache. Two more calls use the same process and a fresh engine over the populated SQLite cache. OS caches remain warm. The graph path links the implementation and test. Flat and lexical modes can also find these files without a path. This single fixture cannot measure general recall, business correctness or token savings. Include setup, retries, review time, client costs and failed attempts in any real evaluation.

See [Measure a coding task](evaluation.md) for the recorded medians and the protocol for client-level trials.
