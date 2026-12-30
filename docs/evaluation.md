# Measure a coding task

Start with a question you can grade independently. For example, can the agent move the express alert to minute 45, keep standard orders unchanged and avoid duplicate notifications? Record unsuccessful attempts and the total cost to obtain an accepted patch.

## Local retrieval check

```sh
python tools/benchmark.py --files 1000 --repeats 5
python -m unittest tests.test_self_index -v
```

The [local benchmark](benchmark.json) uses a synthetic shop and 1,000 generated billing modules. One run on Python 3.12 produced the following medians with a 1,200-unit response budget.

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

Replace MODEL_ID with the model used for that client. Each command creates six independent local clones and one private trial.json. It takes the committed HEAD, omits uncommitted files, removes the clone's origin and alternates which arm goes first. Budget disk space for the full history of each copy. Checkouts isolate file edits. They do not sandbox a client with shell access. Keep unrelated directories inaccessible to the client.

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
