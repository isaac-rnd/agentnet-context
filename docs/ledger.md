# Cost per accepted change

Fewer tool calls can coincide with a higher cost per accepted patch. Try the bundled **fictional** runs. No API key, repository index or telemetry service is needed.

```sh
python -m agentnet ledger examples/ledger-claude-code.json
python -m agentnet ledger examples/ledger-copilot.json
```

| Synthetic Claude example | Native | AgentNet |
|---|---:|---:|
| Tool calls | 12 | 8 |
| Paired tasks | 2 | 2 |
| Accepted patches | 2 | 1 |
| Total USD including setup | 2.00 | 1.60 |
| USD per accepted patch | 1.00 | 1.60 |

The result is −60% savings. One AgentNet run never used the integration. Keep that attempt in the comparison. The [Copilot example](../examples/ledger-copilot.json) includes parent and child spans and no dollar receipts. It counts two AI units per arm and leaves USD and savings null. Neither example is a live comparison.

For raw OTLP JSON and independent review, [measure paired client runs](measurement.md). The instructions below cover the standalone ledger.

## Collect a private ledger

Start from [matched client trials](evaluation.md#set-up-paired-client-runs). Prepare creates a private ledger.json template alongside trial.json. Alternatively copy [a sample ledger](../examples/ledger-claude-code.json) and replace every field with your own data. Remove the synthetic flag for measured runs only.

- Use one client, model and workload per ledger. Assign opaque identifiers to pairs. Record one native and one agentnet row per pair. Bundle every retry into the same row.
- Record acceptance only after independent tests and business review. Set used to true only when AgentNet was actually invoked. Record tool calls, retries and review seconds as nonnegative integers. Reviewer time stays separate from charges.
- Record setup_usd for each arm as a nonnegative decimal string including allocated indexing and setup. Use "0" for known zero cost. Use null for unknown. Do not count an item again in charges.
- Each run needs a list of unique receipt references and USD strings covering all attempts, including rejected work. Use null if any cost is unavailable. Never convert subscription fees, token estimates or model multipliers into per-task payments.
- Supply only the numeric event fields below plus unique event IDs and names. Use an empty list when telemetry is unavailable. Missing metrics propagate as null. Exclude prompts, tool arguments, response bodies, customer identifiers, paths and credentials. Unknown event fields and duplicate IDs are rejected.

```sh
agentnet ledger ../claude-trial/ledger.json
```

## Map your client events

The importer reads a flattened, content-free projection you prepare locally. It does not start a collector or read client session directories. Keep original receipts and raw traces private. Use unique IDs across all rows.

**Claude Code.** Select [API request events](https://code.claude.com/docs/en/monitoring-usage) named claude_code.api_request. Include input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens and cost_usd_micros when available. Input here excludes cached reads and writes. The cost field yields an estimate only.

**Copilot.** In [supported OpenTelemetry runtimes](https://docs.github.com/en/copilot/reference/enterprise-administrators/opentelemetry-reference), project invoke_agent and chat spans. Mark only a root invoke_agent with root true. Child spans require root false and are ignored for usage. Copy github.copilot.nano_aiu, gen_ai.usage.input_tokens and gen_ai.usage.output_tokens when present. The importer divides root nano units by one billion. The github.copilot.cost multiplier never enters dollar totals. Avoid adding cached input to reported totals.

## Interpret the report

For each arm, total USD equals allocated setup plus all billed attempts. Divide by independently accepted patches. Savings percent equals 100 times one minus the ratio of AgentNet to native cost per accepted patch. A missing charge, missing setup, zero acceptances or zero native rate suppresses the percentage. Check only_native and only_agentnet for lost and newly accepted patches. The ledger cannot verify receipt authenticity, reviewer identity, trace completeness or equivalence of the two runs. Use the independent [blind review workflow](evaluation.md#separate-patch-review-from-billing) before making performance claims.
