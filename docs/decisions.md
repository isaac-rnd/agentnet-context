# Follow a decision through code

A policy owner changes a pilot from North to South. Which rules changed, which code still references them and which links need review? AgentNet can keep a bounded history and ask an optional local model to propose additional links.

## Parse more languages

Install the optional parsers in the same virtual environment as the CLI. From the project root, create a temporary manifest beside the example.

```sh
python -m pip install '.[syntax]'
python -c "import json,pathlib; p=pathlib.Path('examples/fulfillment.json'); p.with_name('syntax.json').write_text(json.dumps(dict(json.loads(p.read_text()),parser='tree-sitter')))"
python -m agentnet -c examples/syntax.json sync
python -m agentnet -c examples/syntax.json impact repo/web/retry.ts
```

Look for the test that calls the exported arrow function through an alias. The parser handles selected Java static calls, JavaScript and TypeScript relative imports, TSX methods, and Go functions in the same directory and package. Python retains its standard AST. The built-in scanner remains the default. Switching parsers requires sync.

On a refresh, the index reuses unchanged syntax summaries and resolves edges again after changes. A syntax error leaves the file available as text. Dynamic imports, ambiguous targets, complex scopes, Go receiver methods, dependency injection and runtime dispatch need manual review. A static edge cannot prove execution.

## Compare policy versions

Run the self-contained example. It works on temporary local files.

```sh
python tools/demo_history.py
```

In a private, local-only manifest, set `"decision_history": 10`, then run sync and `timeline RET-42 --budget 8000`. The MCP equivalent is `decision_timeline`. Each entry includes its UTC observation time, snapshot, ticket revision, rule bindings, reviewed and observed hashes, a policy excerpt and a bounded set of paths to implementation and test revisions. The latest change comes first. The first state in the demo has a matching digest, the edit breaks it, and a separate review restores it.

Observation time records when AgentNet saw the change. Validity dates describe when the owner says a rule applies. A matching digest alone cannot establish applicability. Always use a current brief before editing. Historical snapshots cannot be reopened with inspect. Missed intermediate versions cannot be recovered.

Retention is off by default. Choose 1–100 observed changes per ticket. Paths are limited to three hops, 40 visited nodes and eight related symbols or tests. Preserved excerpts contain up to 240 characters. Keep this data private. Remote or grant-managed workspaces cannot opt in. Rebinding source files or disabling retention and syncing clears stored history. Removal from SQLite cannot recall copies or backups.

## Ask a local model for cited links

Use a locally installed Ollama model that supports [structured output](https://docs.ollama.com/capabilities/structured-outputs). Add the following property to a private manifest, replacing the model name with the local model you provisioned.

```json
{"local_llm": {"model": "YOUR_LOCAL_MODEL", "port": 11434}}
```

```sh
agentnet -c /private/project.json sync
agentnet -c /private/project.json extract RET-42 --budget 3000
```

The MCP tool is `extract_links`. The CLI or tool sends up to 900 characters each from the first source segment and up to eight retrieved code and test candidates to the loopback chat endpoint. Use only a trusted local runtime with cloud routing disabled. This feature never installs a model. The operator controls the port and model. Source text is untrusted data.

The request schema restricts the model to the supplied IDs. Each proposal requires two exact quotes, known IDs and a relationship consistent with the target kind. The server adds the revisions and segment-relative line numbers from SQLite. Unknown targets, invalid relationships and fabricated quotes reject the entire response. Empty results are allowed. Check context around both quotes. Even valid quotes can support an incorrect inference. Proposals never update policy or the stored graph. Results use the ordinary snapshot cache. Pin a new model name and sync when replacing weights.

The v0.5 automated tests exercise a local HTTP fixture and invalid generated responses. They do not measure the quality of a live model. Before enabling the tool for a real workspace, test it against a synthetic ticket with known citations and a deliberately unrelated function.
