# Plan a change in an unfamiliar repository

Start with a trusted Git checkout. The local index can surface business language, entry points, tests and service connections before you configure a connector. Treat inferred rules as questions for an owner. Only approved, current policies can govern a ticket.

## First five minutes

After [installing AgentNet](start.md), run these commands inside the project. Replace refund_order with your own symbol.

```sh
agentnet onboard .
agentnet -p . blueprint
agentnet -p . plan refund_order
agentnet -p . route refund_order
```

To try the complete flow without touching a real project, run `python tools/demo_blueprint.py` from the source archive. It creates a disposable shop, discovers a refund endpoint, a table and an event, moves a consumer and confirms that the old handoff stops working.

New onboarded private manifests set discover_history to true. The main repository scan considers up to 50 recent Git subjects, filtered to changes touching in-scope indexed paths. Subjects mentioning configured tickets or containing language such as must or never can reach retrieval. This may include historical text no longer present in the tree. Set discover_history to false and resync for ticket-only history. Set history to 0 to exclude both. To avoid history from the first scan, use a separate trusted manifest with root and history set before running sync. Existing manifests keep their prior behavior.

The blueprint lists up to six candidate statements sampled from indexed Markdown, comments, docstrings and qualifying Git subjects. It scans at most 12,000 indexed chunks and 512 candidates. Each quote carries an evidence ID, revision and segment-relative line. Read the surrounding context. Never promote a suggestion without verifying scope, dates, source and owner.

## Trace a possible effect

The reconciler matches literal routes, topics and tables across the main checkout and [configured repositories](intelligence.md). It looks for HTTP method and path pairs, publish and subscribe operations and selected SQL reads and writes. It groups complementary roles as candidate connections and marks unmatched endpoints as unpaired.

For example, a storefront call to POST /refunds may reach a billing handler. That file can publish refund.issued and write the refunds table. A subscriber and a report reading that table appear as possible downstream files. Plans walk two rounds of shared file references, in either direction. A matched file can contain unrelated functions. Confirm ownership and direction before editing.

Literal scanning does not resolve dynamic paths, import aliases, database connections or deployment boundaries. The same string in different systems may be unrelated. The scan considers the first 2,000 characters per line, caps the index at 10,000 endpoints and shows up to 12 points per contract. Blueprint shows 25 groups. Treat truncated results as partial.

Run sync or enable the watcher after edits. Each successful sync replaces inferred endpoints transactionally. The reconciliation counts distinguish additions, retirements and unique relocations. A move requires a single old and new location with the same contract, kind and role. Renamed keys become a removal and an addition. AgentNet leaves declared contracts, policies and source files untouched.

## Budget a plan

```sh
agentnet -p . plan refund_order --window 16000 --reserve 6000 --budget 4000 --share
agentnet -p . plan RET-42 --scope '{"product":"shop"}'
```

Window is the remaining context allowance before this request. Reserve protects space for the reply, edits and other work. Both use the configured tokenizer or AgentNet's local units. AgentNet does not read a client's true remaining window automatically. The effective response cap is the smallest of the requested budget, available space and task limit.

| Task | Default upper limit |
| --- | ---: |
| Exact symbol | 1,600 |
| Discovery | 2,600 |
| Matched contracts | 4,200 |
| Policy-bound ticket | 5,400 |

Required fields must fit or the response becomes incomplete. Optional excerpts may be omitted. A provisional plan is a starting point. A plan with clarify or incomplete requires more information. Check the authority, implementation candidates, affected files, linked tests and boundary cases before changing behavior.

For a single unique symbol, route_context can deliver the complete indexed unit when it fits. Look for complete_unit=true before deciding whether to read it again. This refers to the indexed function or method, excluding unrelated file context. Multi-chunk units over 10,000 characters fall back to an excerpt.

## Hand off between clients

Use --share on the CLI to create a handoff. Pass its opaque ID to another client targeting the same private manifest. That client can invoke resume_plan or the operator can run `agentnet -p . resume-plan HANDLE`. The MCP tools implementation_plan and resume_plan are read-only. Models cannot mint handoffs.

The local database keeps at most 32 packets. Reads require current permissions, the same snapshot and calendar day, and a lifetime under 15 minutes or the remaining grant, whichever is shorter. Suspension invalidates packets. A sync with remote sources or an access file invalidates prior packets even when content appears unchanged. Shared plans can contain business examples and source text. Protect the index and send handles only to authorized clients. This mechanism cannot retract copies that clients already received.

## Check the actual integrations

```sh
agentnet -p . setup codex
agentnet -p . setup claude
agentnet -p . setup copilot
```

The setup commands preview configuration. For Codex, copy the toml field into the appropriate trusted configuration only after reviewing it. With a configured ticket, add --check TICKET and the required --scope to exercise a real local MCP connection without invoking a model. A successful probe validates the server, not the host application.

To test logged-in Claude Code or Copilot CLI from a machine containing the executables and the MCP extra, run the following command in the source directory. Each installed client can consume quota. Use a trusted user profile. The command runs the executables in temporary folders without modifying their persistent settings. Normal client logging, custom hooks and account policies can still apply.

```sh
python tools/check_clients.py claude copilot
```

The [host check](../tools/check_clients.py) stages a synthetic error, generates a random case ID outside the checkout and checks that the host returns that ID, the expected failure and the contrast field. It prints only the status and exit code. It does not request credentials. Review the [Claude CLI reference](https://code.claude.com/docs/en/cli-reference) and [Copilot CLI reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) if your installed flags differ.

## Compare usage and accepted patches

[Explore a synthetic dashboard](https://isaac-rnd.github.io/agentnet-context/savings.html). The example illustrates why a smaller prompt can still lead to higher cost per accepted patch.

```sh
agentnet savings examples/paired-usage.json --html ../usage.html
```

Use the [example schema](../examples/paired-usage.json) for one matched pair per project label. Give repeated tasks unique labels. Provide multiple JSON files to switch between studies. Supply total client-reported input, cached input when available, output, calls, elapsed seconds and a boolean grade per arm. Use null for unavailable charges. USD entries are nonnegative decimal strings. Totals require all billed amounts plus explicit setup costs. Rejected work stays in the numerator. This dashboard trusts operator-provided data. For blinded grading, usage integrity checks and receipt reconciliation use the [trial workflow](measurement.md).

A small live Codex integration pilot exercised route_context on three pinned Python libraries, plus preflight and plan resumption in a synthetic shop. The control and treatment both used the same restricted source reader. Results varied between runs. The pilot provides no general savings estimate. Claude Code and Copilot configurations were checked locally through MCP. Live host verification for those two clients remains open.
