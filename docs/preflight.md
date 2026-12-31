# Which customer gets the wrong result?

[Compare the staged bug and its fix](https://isaac-rnd.github.io/agentnet-context/patch.html). In this synthetic shop a North member with the pilot enabled may return an item on day 15. A South member with otherwise identical inputs may not. Removing one region check gives both customers the longer window.

Patch preflight checks a staged Git change against the current ticket, approved policy and reviewed examples. It interprets a limited subset of Python and [typed Java and TypeScript predicates](verification.md) locally without importing project code. The HTML report keeps every case. The MCP response carries counts, rule citations, the first failure per target and a one-input comparison when available.

## Try it offline

From the extracted AgentNet source directory with Python 3.11+ and Git, choose a new directory for the demo.

```sh
python tools/demo_preflight.py --keep ../shop-review
python -m agentnet -c ../shop-review/reviewed.json preflight --html ../shop-review/staged.html --tests ../shop-review/test_policy.py
```

The second command exits 1 by design. Open staged.html. C001 incorrectly allows a return on day 15 in the South. C009 correctly allows it in the North. Both decisions have the same inputs except region. The paired assertions in test_policy.py cover both. Review them before adding them to your tests. Running an exported test imports the project module and can execute project code.

To stage the supplied correction in this disposable demo, run the following commands from the same directory.

```sh
python -c "import shutil; shutil.copyfile('../shop-review/correct.txt','../shop-review/shop/returns.py')"
git -C ../shop-review/shop add returns.py
python -m agentnet -c ../shop-review/reviewed.json sync
python -m agentnet -c ../shop-review/reviewed.json preflight --html ../shop-review/fixed.html
```

The result is 109 preserved outcomes and three intended changes. The demonstration uses synthetic records and requires no model, hosted service or API key.

## Prepare your own decision

1. [Onboard](start.md) a Git root with a commit. Add the approved ticket and policy to your private manifest, including owner, scope, effective dates and revision. Keep the target clean through review.
2. Write an independent [case table](behavior.md) or adapt the [finite grid](../examples/cases/returns-grid.json). Select boundary values, excluded customers and flag states. Use synthetic data. The grid expands the Cartesian product of the named domains in file order. The before and expected expressions represent your understanding of the policy. Ask its owner to inspect the resulting rows.
3. Bind the inspected draft to one function per ticket and exact scope. The command below uses example paths. Keep the manifest, draft and exports outside the repository.

```sh
agentnet expand-cases grid.json --output draft.json
agentnet -c agentnet.json sync
agentnet -c agentnet.json review-cases draft.json --target 'returns.py#return_allowed' --output reviewed.json
agentnet -c reviewed.json sync
```

Review checks the clean HEAD blob against every before value. The review digest covers the baseline blob, target, ticket binding, rules, scope and cases. Keep reviewed.json beside the original manifest. After staging edits in the project, refresh the reviewed index with sync or its watcher.

```sh
agentnet -c reviewed.json sync
agentnet -c reviewed.json preflight --budget 4000 --html review.html
agentnet -c reviewed.json preflight --tests test_regression.py
```

Use --tests only after a failure. Each failed table produces one regression example and an optional contrast. Adjust module imports for your project layout. Both output options require new files. Reports and tests contain private examples. Keep them local and protect them after access changes.

## Editor and agent workflows

The VS Code command **AgentNet: Check Staged Decisions** uses the onboarded private manifest. To activate reviewed tables there, back up that manifest, inspect the new reviewed file, then copy its contents into the original private manifest, preserving project root and access settings. Run **AgentNet: Index This Project** again. Reopen the panel after each edit. Without bindings, the panel reports incomplete coverage.

For [MCP](clients.md), configure the server with the reviewed manifest and restart it. The read-only patch_preflight tool appears only when a target is configured. Its sole argument is budget. The tool cannot stage changes, select paths, approve cases or write tests. It can share policy, inputs and decisions with your model. Repeat a check after a correction. Stop on missing or incomplete evidence.

## Result and coverage

| Exit | Meaning |
| --- | --- |
| 0 | Every staged file has coverage and all reviewed decisions match. |
| 1 | A reviewed example fails. Uncovered files remain visible. |
| 2 | Invalid request, stale index or evidence, access failure or export error. Refresh or review before proceeding. |
| 3 | Unknown or incomplete. Check scope, staged content, supported syntax and response budget. |

Use modified regular files in the main Git root. The following limits describe Python modules. Each must contain a single undecorated function of required named parameters, optional simple assignments and a final return. Supported expressions include scalar literals, names, negative numeric literals, comparisons, and, or, not and conditional expressions. Unsupported syntax includes calls, annotations, imports, attribute access, loops, defaults and side effects. Limits are 8 KiB and 256 syntax nodes per module, 500 rows per table and 32 affected tables per check.

A pass applies only to the reviewed grid. Missing cases, an incorrect policy translation, runtime wiring or downstream effects can still change behavior. Keep your test suite and code review. Use [Behavior Diff](behavior.md) with independent observations for richer functions, other languages and integration tests.

No staged edits, changed signatures, added or deleted files, unbound files, undecided outcomes and staged bytes differing from the indexed working file prevent an all-clear. Line ending normalization permits CRLF checkouts. Unbound file contents and names are omitted from the report. A changed policy or review blocks the read. Review again after the target baseline changes.

## What the fixture measures

The [reproduction script](../tools/demo_preflight.py) tests six separate faults in the same 112-case grid. Each is detected. The missing region check produces three unexpected changes. The compact response omits the full case matrix. The script prints both lengths in AgentNet units using the same tokenizer. These are local response sizes. They cannot establish session token savings, client charges or real-world detection rates.
