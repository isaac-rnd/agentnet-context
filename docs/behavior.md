# Who else does this patch affect?

A new returns pilot gives North members 30 days. A patch checks membership and the feature flag, but forgets the region. The existing test passes. A South member returning an ordinary sale on day 15 now gets an unintended benefit.

[Inspect this failure in the interactive dashboard](https://isaac-rnd.github.io/agentnet-context/changes.html). Filter to cases needing attention, then open the evidence graph and follow PR-17 to return_allowed.

## Try the two examples

From the source checkout with Python 3.11+ and SQLite FTS5, run the following. The demo executes only bundled synthetic Python fixtures in fresh directories. Review the example source before running.

```sh
python tools/demo_behavior.py --keep ../agentnet-demo
cd ../agentnet-demo/returns
agentnet -c business.json brief RET-42 --examples --scope '{"product":"shop"}'
agentnet -c business.json compare RET-42 --scope '{"product":"shop"}' --base base.json --candidate candidate.json
```

The first command needs no installation. For the remaining commands install the CLI from the checkout with `python -m pip install .` before changing directories. Choose a fresh location for each run. Omit --keep for a temporary run.

| Example | Faulty result | After correction |
|---|---|---|
| RET-42 | One South return incorrectly allowed. Two intended changes and six preserved cases. | Two changes and seven preserved. |
| OPS-12 | The threshold changes from 60 to 45 but two events still produce duplicate notifications. | Two changes and two preserved. |

The saved checkout intentionally ends on the faulty implementation. Its comparison exits 1. The corrected run is demonstrated before restoring the fault. Comparing fixed.json against the restored source returns unknown. The shipping worker uses an in-memory set to illustrate a repeated delivery in one process. Production idempotency needs a separate design.

## Review a decision table

Keep trusted files outside every checkout. Start from a synced manifest with [reviewed policies](advanced-sources.md#edit-the-project-file-by-hand). Inspect the ticket, exact scope, policy owner, source revision and effective dates. Prepare a JSON draft like [the returns table](../examples/cases/returns.json). Use synthetic, non-sensitive inputs. Values are scalar JSON. Null expected means unresolved. The runner name should include its version.

```json
{
  "ticket": "RET-42", "scope": {"product":"shop"}, "runner": "shop-tests/1",
  "cases": [
    {"id":"inclusive","input":{"days":30,"region":"north","member":true,"final_sale":false,"pilot":true},"before":false,"expected":true},
    {"id":"south","input":{"days":15,"region":"south","member":true,"final_sale":false,"pilot":true},"before":false,"expected":false}
  ]
}
```

Have the owner confirm the expectations independently of the patch. A generated example is a draft. The following command explicitly accepts the inspected file into a **new** manifest beside the original. It never overwrites the old one.

```sh
agentnet -c agentnet.json review-cases cases.json --output reviewed.json
agentnet -c reviewed.json sync
agentnet -c reviewed.json brief RET-42 --examples --scope '{"product":"shop"}'
```

The review binds the table to the ticket revision, exact scope and all applicable rule definitions including owner, digest and validity. A change to any of these requires review again. The digest detects changes and cannot authenticate the approver. The operator controls the manifest. A new manifest gets its own index.

The extended brief includes all cases and up to one implementation and one test excerpt, with source IDs and paths where available. Use inspect_evidence to expand clipped excerpts. A small budget yields incomplete instead of silently dropping cases. Stop on clarify, incomplete or unmapped. Plain brief retains its original format.

## Check the one-call result

When all inputs share a schema, example_columns names each column of the examples array. Match by position. The input fields start with input. Mixed schemas retain self-contained objects. Look for an intent of change, preserve or unresolved.

Run `python tools/eval_brief.py` in the source checkout. On the bundled returns fixture, the standard brief followed by two inspections returned 1,566 local units across three requests. The extended brief returned 1,486 in one. The replay checks all nine inputs, expectations and intents, the source paths, both complete code excerpts, the task and the policy text. Other metadata differs. This is a scripted local comparison without a coding model. Client tool selection, retries, cache prices and actual spend remain unmeasured.

## Connect your test runner

1. Sync on the base revision. Create a plan. Run your own trusted test adapter against each supplied input. Keep the plan fields intact and fill only results. Store this as base.json.
2. Apply the patch, sync again and create the candidate plan with --base. Run the same adapter and save candidate.json. Use the same local calendar day, policy, table and runner for both.
3. Compare against the active candidate index. Repeat after any indexed change.

```sh
agentnet -c reviewed.json case-plan RET-42 --scope '{"product":"shop"}' > before-plan.json
# Collect base.json with your trusted test adapter before editing.
agentnet -c reviewed.json sync
agentnet -c reviewed.json case-plan RET-42 --scope '{"product":"shop"}' --base base.json > after-plan.json
# Collect candidate.json with the same adapter.
agentnet -c reviewed.json compare RET-42 --scope '{"product":"shop"}' --base base.json --candidate candidate.json
```

A minimal adapter for the returns example follows. Run in a trusted test environment with the appropriate version of returns on its Python path. Invoke as `python adapter.py before-plan.json > base.json`, then repeat for the candidate. Never substitute the expected outcomes for observations.

```python
import json, sys
from returns import return_allowed

with open(sys.argv[1], encoding="utf8") as f:
    plan = json.load(f)
for key, inputs in plan["inputs"].items():
    plan["results"][key] = {"status":"ok","value":return_allowed(**inputs)}
print(json.dumps(plan))
```

Only an ok result with one scalar value counts. Mark unstable results with a status such as flaky or skipped. The candidate pins the full baseline document and must match the current snapshot, including indexed working-tree revisions and repository heads. Files outside the [scanner](architecture.md) and untracked Git changes do not participate. Stage intended new files. Use independent controls for build artifacts and runner provenance. The two JSON files are operator-provided evidence, not authenticated execution records.

| Outcome | Meaning |
|---|---|
| intended_change / preserved | Both observations match the reviewed before and expected outcomes. |
| missed_change / unexpected_change | The original outcome remains when a change was required, or the new behavior is wrong. |
| existing_violation | Both observations violate the expected outcome and disagree with the stated baseline. |
| unknown | Missing, unresolved, unstable, incompatible or otherwise unverifiable evidence. |

One confirmed failure takes precedence over unknown cases. **Exit codes** are 0 for all sampled cases passing, 1 for a confirmed failure, 2 for invalid input, policy or index errors, and 3 for unknown. A pass applies only to the supplied examples. Retain independent tests and normal CI.

## Inspect a private dashboard

From the saved returns directory, use the following command to export a new private file.

```sh
agentnet -c business.json dashboard RET-42 review.html --scope '{"product":"shop"}' --base base.json --candidate candidate.json
```

The offline file includes all supplied case inputs and observed values for the comparison, plus source excerpts and policies. Use only sanitized observations. Never publish a private export. The [public example](https://isaac-rnd.github.io/agentnet-context/changes.html) is built from synthetic data.

## Use with a coding client

Request change_brief with examples set to true. Use the same ticket and scope. To expose behavior_diff, the operator must explicitly start the server with both observation paths.

```sh
agentnet -c business.json serve --base base.json --candidate candidate.json
```

MCP clients can request a comparison for a ticket and scope. They cannot supply file paths or execute a runner. The first case prioritizes failures, then unknowns. Inspect counts and truncation before drawing conclusions. See [client configuration](clients.md).
