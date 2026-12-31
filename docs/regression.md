# Pick regression cases and explain a change

A patch extends returns to 30 days for eligible North customers. Dropping a region check accidentally extends the window in the South. Which test would catch that mistake? What should a reviewer see?

[Open the nine-case review](https://isaac-rnd.github.io/agentnet-context/changes.html). Choose Needs attention to find the unexpected change. Choose Preview PR summary to check the Markdown, then download it. This public example uses synthetic data. Keep your own HTML private because it contains evidence, policy and inputs.

## Run the larger experiment

From the repository root, use Python 3.11+ with the [CLI installed](index.md). The [demo](../tools/demo_regression.py) runs the bundled synthetic returns function in a temporary checkout. Use a fresh directory to keep the reports.

```sh
python tools/demo_regression.py --keep ../agentnet-regression
cd ../agentnet-regression
agentnet -c reviewed.json select-tests RET-42 --scope '{"product":"shop"}' --base base.json --reference reference.json --mutants variant-*.json
```

The last command uses shell glob expansion. Supply each file explicitly if your shell leaves the asterisk intact.

The fixture crosses seven day values with two regions and three independent flags, giving 112 examples. The reference passes every case. Six variants each introduce one fault. The smallest set covering all six observed faults has six cases.

| Case | Condition that exposes the fault |
|---|---|
| C001 | A South member requests a return on day 15. The region restriction is missing. |
| C010 | A North member requests a return on day 15 while the pilot is off. |
| C011 | The customer bought a final-sale item. |
| C013 | A North customer lacks membership. |
| C025 | The implementation incorrectly excludes day 30. |
| C097 | The implementation accepts a negative age. |

These cases are a quick feedback loop for the supplied faults. Run required CI and the full independent acceptance suite. Other faults may need other cases. The experiment measures discrimination on a synthetic policy. It gives no estimate of production runtime or financial savings.

## Use your own observations

Follow [Behavior Diff](behavior.md) to review a table and capture the baseline. Use the same baseline file to make candidate plans for a passing reference and each faulty variant. Run your trusted adapter outside AgentNet, save results, and keep a separate file per snapshot. Use the same reviewed inputs, scope, runner and calendar day. A reference with missing results or a baseline that disagrees with the table stops selection. Execution and runner identity are operator assertions.

Supply 1 to 128 distinct variant files. Repeat --always CASE_ID for mandatory cases. The result lists selected IDs and the variant snapshots each detects. AgentNet minimizes case count exactly for up to 14 detectable variants remaining after mandatory cases. For larger sets it chooses the case covering the most remaining variants at each step. This greedy result can be larger than the minimum.

A complete variant with no observed failure appears in survivors. Any missing or unstable case puts a variant in incomplete_variants, even when another case caught it. Either list makes the result partial. A covered result says only that the supplied observations detected every variant. Selection never executes repository code or changes CI.

## Prepare a pull request report

The larger experiment leaves the missing-region variant indexed. From the directory created above, run the following command. It writes checks.md and intentionally exits with status 1.

```sh
agentnet -c reviewed.json pr-report RET-42 --scope '{"product":"shop"}' --base base.json --candidate variant-region.json --output checks.md
```

Expect 3 unexpected changes, 3 intended changes and 106 preserved outcomes. A comparison requires a candidate matching the current index. Missing evidence or incompatible observations cannot produce a pass.

Omit --output for stdout. File output requires a new Markdown path. The default report contains counts, date, snapshot and review identifiers, and a reproduction command. Review the identifiers before sharing. Use --private-case-ids only for local diagnosis. The report never posts to GitHub.

Optionally supply --ledger FILE --pair PAIR_ID to include tool calls, retries, review time and reported paid spend excluding setup from one AgentNet run. The operator chooses the association. The [usage ledger](ledger.md) cannot prove that it belongs to this patch. Missing spend stays unknown.

| Exit | Meaning |
|---|---|
| 0 | Covered selection or passing comparison |
| 1 | Observed business failure |
| 2 | Invalid arguments or input |
| 3 | Partial selection or unknown comparison |

## Use with MCP

After [setting up your client](clients.md), provide the observation files at server startup. For the larger experiment the equivalent shell invocation is below.

```sh
agentnet -c reviewed.json serve --base base.json --candidate variant-region.json --reference reference.json --mutants variant-*.json
```

Replace serve with setup claude or setup copilot to generate a client configuration with these paths. The base and candidate pair enables behavior_diff and pr_summary. The reference and variants additionally enable select_regressions. In a client configuration, list absolute filenames individually and include the desired tools in the allowlist. The model supplies ticket and scope. It cannot choose file paths, add private IDs, attach a ledger or execute the variants. Selection reports can include case IDs. Only provide files suitable for the connected client.
