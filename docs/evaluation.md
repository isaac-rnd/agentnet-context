# Measure a coding task

Start with a question you can grade independently. For example, can the agent move the express alert to minute 45, keep standard orders unchanged and avoid duplicate notifications? Record unsuccessful attempts and the total cost to obtain an accepted patch.

[Review three coding tasks on public source releases](replay.md), including the search ranks and test results.

## Local retrieval check from v0.3

```sh
python tools/benchmark.py --files 1000 --repeats 5
python -m unittest tests.test_self_index -v
```

The v0.3 [local benchmark](benchmark.json) uses a synthetic shop and 1,000 generated billing modules. One run on Python 3.12 produced the following medians with a 1,200-unit response budget.

| Method | First query | Memory hit | Disk hit | First two results |
|---|---:|---:|---:|---|
| Lexical | 83.47 ms | 27.36 ms | 26.85 ms | Function and README |
| Flat hybrid | 114.10 ms | 28.91 ms | 35.92 ms | Function and README |
| Graph | 112.75 ms | 31.93 ms | 32.44 ms | Function and test |

Lexical retrieval had the fastest first query. The graph exposed the path to the test. These figures cover one ticket on one machine. The second command indexes AgentNet's own Python package and checks discovery of the freshness function. Neither exercise calls a coding model.

## Set up paired client runs

Choose a small, trusted local Git repository with committed changes and a documented business requirement. Use a clean project without embedded agent configuration, submodules or sensitive history. Both arms should have access to the same business documents. Keep independent acceptance tests outside the model's workspace. Pick the task, tests, time limit and review rubric before looking at results.

```sh
python tools/trials.py prepare /path/to/project ../claude-trial --client claude-code --model MODEL_ID --pairs 3 --task "Implement OPS-12 and verify the express alert boundary."
python tools/trials.py prepare /path/to/project ../copilot-trial --client copilot --model MODEL_ID --pairs 3 --task "Implement OPS-12 and verify the express alert boundary."
```

Replace MODEL_ID with the model used for that client. Each command creates six independent local clones and two private files. The trial.json file records the study. The [ledger.json template](ledger.md) omits the task and checkout paths. It takes the committed HEAD, omits uncommitted files, removes the clone's origin and alternates which arm goes first. Budget disk space for the full history of each copy. Checkouts isolate file edits. They do not sandbox a client with shell access. Keep unrelated directories inaccessible to the client.

## Run and score

1. Use the listed order in trial.json. Start a fresh session per checkout with the same client version, model, prompt, permissions and time limit. Clear any shared memory. Disable AgentNet for native runs. Use the client's normal search tools.
2. For the agentnet arm, prepare a separate private manifest pointing to that checkout, sync it and [enable MCP](clients.md). Include setup and refresh costs in the measurement. Keep client logs and manifests outside the clones.
3. Run the same hidden tests and independent business review on every patch. Set `accepted` to true only if both pass. Include failed attempts, retries and timeouts. Fill in total `tool_calls` and elapsed `seconds` for each row. Preserve the original revision, model and arm labels.
4. Enter measured `input_tokens`, `output_tokens` and `cost_usd` when the client exposes them. Leave unavailable figures null. Use actual billed amounts including any caching discounts and failed attempts. Never convert local AgentNet units to billable tokens.

```sh
python tools/trials.py report ../claude-trial/trial.json
python tools/trials.py report ../copilot-trial/trial.json
```

The report keeps the two arms separate. It divides total observed spend, including rejected patches, by the number accepted. Missing cost data or zero accepted patches gives null. The tool prepares checkouts and validates operator-entered measurements. It does not launch either client or attest to the measurements. No live client cost comparison is available for this preview.

## Can an agent find the number?

Another author, who did not see AgentNet, wrote 60 rules in plain language for six business applications: a clinic, fishing licences, event tickets, boat berths, accounting and staff holidays. In 24 cases the code had the same number, in 24 cases it had another one, and 12 rules had nothing in the code. An agent then used `agentnet link` to suggest the numbers.

| | Mid-size model | Small model |
|---|---:|---:|
| Right line, of 48 rules that are in the code | 48 | 44 |
| Wrong line | 0 | 1 |
| Rules without code that it left alone, of 12 | 12 | 12 |
| Right result (agrees or differs), of the right lines | 47 | 43 |

In both runs, one more result said "choose the unit", because the code writes 31536000 without saying that it counts seconds.

**What to know about these numbers**

- Each column is one run. The applications are public, so a model may have seen them before.
- **We improved AgentNet with this test.** In the first run, the agent found all 48 lines, but AgentNet refused 9 of them, such as `'3 month'` in SQL. The table shows what AgentNet does now with the same answers. So it is a blind test of the agents, but not of AgentNet.
- **One run failed completely.** The small model misread a field name and sent nothing useful. We renamed the field, wrote clearer instructions in the tool, and started a new run. That is the run in the table.
- The one wrong line is a second sign-in time in the same application, for administrators.

Matching by similar words alone was much worse. On 24 other pairs by another author, it found 2 of 12 real differences and reported 3 false ones. That is why AgentNet does not claim a difference from words alone.

## Real change requests

This asks for changes that really happened in four open-source projects. The question is the maintainers' own changelog entry in Flask and Werkzeug, and the title of the commit in Preact and Hono. AgentNet sees the code, documentation and past commits from **before** the change. An answer is right when it names a function that the maintainers then edited.

| Project | Language | Questions | Before | Version 1.5 |
|---|---|---:|---:|---:|
| Flask | Python | 85 | 24 | 49 |
| Werkzeug | Python | 192 | 23 | 95 |
| Preact | JavaScript | 271 | 61 | 110 |
| Hono | TypeScript | 319 | 50 | 110 |
| **All** | | **867** | **158** | **364** |

So about 4 in 10 answers point to the right place, and the others do not. We chose the settings on two other projects, Click and Jinja, but we looked at all of them while fixing mistakes. No model ran, so this shows what an agent is given, not what it does with it.

```sh
git clone https://github.com/pallets/flask ../projects/flask
git clone https://github.com/pallets/werkzeug ../projects/werkzeug
git clone https://github.com/preactjs/preact ../projects/preact
git clone https://github.com/honojs/hono ../projects/hono
python tools/eval_changes.py ../projects
```

### Does it see all functions?

For JavaScript and TypeScript, AgentNet uses its own small reader. We compared it with the official TypeScript compiler on five projects: Express, Axios, Preact, Zustand and Hono. It found 1,574 of 1,607 functions outside the tests, which is 98%. It also lists routes and tests by their title.

## Compare returned context in v0.4

```sh
python tools/eval_context.py
```

The [raw results](context.json) compare three retrieval strategies on the [Java and TypeScript example](mapping.md). Each strategy has the same discovery budget. A fixed answer key checks that both functions and both test callers are identified by symbol ID. Successful strategies then make the same four inspection calls and check the source bodies. The table includes those inspections.

| Strategy at a 3,000-unit discovery limit | Symbols found | Calls | Response bytes | AgentNet units |
|---|---:|---:|---:|---:|
| One graph search for the whole ticket | 4/4 | 5 | 3,337 | 2,334 |
| One graph search per clause | 4/4 | 6 | 4,278 | 2,954 |
| Map the ticket | 4/4 | 5 | 2,617 | 1,871 |

Against the single search, mapping returned 19.8% fewer local units at the same call count. At an 800-unit discovery limit, the single search found three IDs, the search per clause found two and mapping found four. Search returns excerpts, while mapping returns compact proposed links. The fixture uses known training terminology. This regression test has a fixed answer key. It cannot establish client costs. It excludes request framing, model reasoning, tool selection, retries and generated patches.

## Separate patch review from billing

Use this alternative to manual scoring when you have real sessions, an independent reviewer and itemized USD costs. Keep the study outside the repository. Never commit customer patches, client session logs or receipts.

1. Start with the prepared checkout pairs above. Finish all client runs under the same time and resource limits. Keep each checkout at the original HEAD. Leave text changes uncommitted and stage intended new files. Keep a record of charge IDs and amounts for every attempt.
2. Freeze the patches with the following command. It creates a new private audit directory and a review subdirectory with randomized filenames.

```sh
python tools/audit_trials.py blind ../claude-trial
```

3. Only the authorized independent reviewer should receive the review bundle, the original task and the fixed acceptance rubric. Keep the assignment key and costs separate. Check that patches and their contents do not identify the client or arm. Apply each patch in an isolated checkout of the stated revision. Run the same hidden tests and business review. Mark rejected attempts false, including empty patches. Complete the reviewer label and the accepted fields in review/grades.json, leaving the labels and digests intact.
4. Separately, the operator completes audit/charges.json with an operator label and a list of charges for each checkout. Each charge needs a unique receipt reference and a nonnegative decimal USD string. Include retries, setup costs and rejected attempts. Retain the underlying receipts for independent verification. An unallocated subscription fee or token estimate cannot establish a per-run charge.
5. Return the grades to the review directory, then run the report.

```sh
python tools/audit_trials.py report ../claude-trial/audit
```

Cost per accepted change is total spend for an arm divided by accepted patches. Savings are the percentage reduction from the native rate. Negative values mean higher cost. The report withholds the percentage if either arm has no accepted changes or native spending is zero. Compare the acceptance counts before drawing conclusions. Repeat across representative tasks, repositories and models.

The audit checks pairing, distinct operator and reviewer labels, patch digests and unique receipt references. It cannot authenticate a reviewer, detect every clue about the arm or verify that billing entries came from a provider. No independent live-client savings figure has been established.
