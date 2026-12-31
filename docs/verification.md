# Focused context and autonomous verification

[Find the missing test in the interactive shop](https://isaac-rnd.github.io/agentnet-context/verify.html). A test suite can check days 29 and 31 and still miss a change from an inclusive deadline to an exclusive one. AgentNet uses reviewed examples to challenge a proposed policy expression, then suggests a specific input for the owner to review.

## Reproduce the results

From the extracted source with Python 3.11+ and Git, run these commands. Use a new directory for the synthetic checkout.

```sh
python tools/demo_verification.py
python tools/demo_preflight.py --keep ../shop-review
python -m agentnet -c ../shop-review/reviewed.json focus RET-42 --scope '{"product":"shop"}' --metrics
python -m agentnet -c ../shop-review/reviewed.json mutate-cases examples/cases/returns-grid.json
```

The first command uses a fresh baseline checkout. The second leaves a faulty patch staged for inspection. The final command returns 3 because two variants remain indistinguishable on the supplied examples.

## Deliver the next likely reads

For an exact ticket ID, call change_brief with focus=true and the applicable scope in MCP. Use the focus command in a terminal. To inspect individual case IDs, use change_brief with examples=true instead and raise the budget as needed. For ambiguous tasks, start with route_context.

The focused reply keeps the task, active policy text, owner, revision, dates, scope, applicable decision notes and guard status. It predicts the next symbol and test from the reviewed target, graph ranking, available feedback and likely callers. Each excerpt includes a source ID, revision, starting line and clipping flag. Verify candidates before editing. A small budget may omit excerpts or return incomplete. A missing scope, stale table or undecided example blocks delivery of a ready brief.

Inputs with identical before and expected values are grouped only when all other axes match. Each row in products describes the Cartesian product of its input lists followed by the two outcomes. The groups preserve the reviewed input and outcome combinations. They do not imply results between sampled values. Individual IDs remain available in the full table. For irregular input schemas or a larger compressed representation, the reply retains the original rows.

The baseline fixture compresses 112 examples into seven groups. The [experiment](../tools/demo_verification.py) measures two replies at the same snapshot and budget. It includes policy and predicted code in both. The focused reply used about 71% fewer AgentNet units on this example. This comparison measures serialized responses only. It does not predict provider charges or end-to-end savings.

Use agentnet -p . integrate ../private-bundle --focus to opt into focused Claude hook delivery for reviewed tickets. Supply --scope for scoped policies. Existing hooks retain their previous behavior. Re-export and inspect the [client configuration](start.md) before enabling it. This may send reviewed inputs and code excerpts to the model. The Copilot profile suggests focused reads for known tickets.

## Find gaps with policy mutations

Use a reviewed table and the [grid format](../examples/cases/returns-grid.json). The grid may include additional domain values. The expected expression must produce boolean outcomes and agree with every reviewed case. The before expression must also match. Mutations alter one comparison, numeric bound or boolean condition at a time. This checks sensitivity to changes in the policy expression. It neither edits your checkout nor runs a generated program.

| Signal | How to interpret it |
| --- | --- |
| detected | A reviewed case distinguishes this variant. The report gives its first ID. |
| survivors with a suggestion | An additional grid input distinguishes the variant. Verify the proposed outcome with its owner. |
| survivors without a suggestion | The supplied grid cannot distinguish the variant. Equivalence remains unproven. |
| unchecked | The changed expression could not be evaluated safely. |
| greedy_suite | A deterministic subset covering detected variants. Keep independent regression and integration tests. |

The experiment removes all 16 day-30 examples. Detection drops from 22 of 24 to 20 of 24. Reinstating the boundary catches two variants. The remaining two also accept day 14 through a second branch, which the original policy already accepts through its first branch.

Exit 0 means all generated variants were detected. Exit 1 means a proposed missing case exists. Exit 2 means invalid input or unavailable evidence. Exit 3 means the check is inconclusive. Limits are 500 grid rows and 96 mutations. Suggestions never update approved examples automatically.

## Java and TypeScript preflight

Install the syntax extra with the installer. Keep the CLI and VS Code runtime on the same release.

```sh
python install.py /path/to/project --syntax
```

Use [the staged review workflow](preflight.md) with a target such as Returns.java#allowed or returns.ts#allowed. Bind the clean baseline before editing. For example, a Java target can have this form.

```java
public final class Returns {
    public static boolean allowed(int days, boolean member) {
        final boolean eligible = member && days >= 0;
        return days >= 0 && days <= (eligible ? 30 : 14);
    }
}
```

The corresponding TypeScript form is below.

```typescript
export function allowed(days: number, member: boolean): boolean {
    const eligible = member && days >= 0;
    return days >= 0 && days <= (eligible ? 30 : 14);
}
```

Use one public final Java class matching its filename with one public static method, or one exported TypeScript function. Inputs are booleans and signed 32-bit integers. Use typed parameters, optional final or const bindings and one boolean return. Comparisons, strict TypeScript equality, boolean operators and ternaries are supported. Packages, imports, comments, escapes, calls, strings, arithmetic, object access and general control flow are outside this narrow subset. Keep files ASCII, within 8 KiB and 256 named syntax nodes. Tree-sitter checks structure. Run the real compiler, type checker and tests independently.

```sh
agentnet -c reviewed.json sync
agentnet -c reviewed.json preflight --html staged.html --vectors decisions.json
```

The vectors file contains reviewed inputs and expected outcomes for integration into your own runner. Keep it private. Python targets also support --tests. The [runtime comparison](../tools/check_predicates.py) runs only bundled fixtures using Java 21 and Node 24. With the syntax extra installed, run python tools/check_predicates.py. It compares 112 inputs on the original, faulty and corrected versions for each language.

## Replay a local session

Use an isolated JSONL export from one fresh Codex exec run with JSON output or a Claude Code verbose stream-json run. Keep raw output in a private folder outside indexed roots. These traces can include prompts, commands, code and identifiers. The examples analyze existing files and never launch either client.

```sh
agentnet replay-session ../private/codex.jsonl --client codex
agentnet replay-session ../private/claude.jsonl --client claude-code
agentnet replay-session - --client codex --live < ../private/codex.jsonl
```

Standard input also accepts a live stream. Progress summaries go to standard error and the ordered timeline goes to standard output. The tool counts recognized calls, hashes arguments in memory and flags repeated identical reads within a sequence. Unknown tools, commands and writes break the sequence. Repeats can be legitimate after external changes. The tool does not suppress calls, run commands, retain prompts or infer dollar savings. Streams are limited to 32 MB and 20,000 tool calls.

The Codex parser expects one thread.started, turn.started and turn.completed sequence and reads [terminal usage](https://github.com/openai/codex/blob/main/sdk/typescript/src/events.ts). Failed, interrupted or multiple turns cannot supply a completed measurement. Claude replay uses system init, assistant tool_use blocks and terminal result usage. The reported Claude estimate is separate from billing. Missing counters remain null. Cache and reasoning counters may overlap headline counts. Do not add them together.

## Measure an accepted patch

Use the [paired trial procedure](measurement.md) with --client codex and a declared model for an isolated Codex study. For that study only, save each fresh JSONL stream in telemetry under its checkout name, for example 01-native.jsonl. Use the raw Codex stream in place of OTLP. Verify the model separately because terminal usage can omit the provider model. Retain failed attempts in the study and disclose missing usage. An interrupted stream blocks reporting. Do not discard expensive runs to get a complete pair.

Claude Code and Copilot paired studies retain their existing OTLP inputs. Replay summaries are for local diagnosis. The blind review workflow rechecks original telemetry, patch bytes, reviewer grades and separate billing entries. Without attributable charges and setup costs the USD comparison stays unavailable. Live Claude and Codex cost savings have not been measured.
