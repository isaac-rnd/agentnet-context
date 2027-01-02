# Does it lower the cost?

**We don't know yet, so we don't claim it.** This benchmark exists to find out. No run with a real model has been published.

It gives a coding agent the same twelve change requests in four ways, and compares what an **accepted** change costs. Rejected attempts count as cost too.

| Way | What the agent gets |
|---|---|
| `blind` | The code only. This shows the worst case and is never the main comparison |
| `docs` | The same pages as files in the project, and a note that says where they are. **This is the main comparison** |
| `curated` | Only the approved rules, written into the agent's instructions. This is the hardest to beat |
| `agentnet` | The pages in AgentNet, with rules approved by a person |

Six requests need a decision that is not in the code. Two also affect another part of the code. Four need no document at all, and show what AgentNet costs when it can't help.

## Try it for free

```sh
python -m tools.bench check
python -m tools.bench run ../bench-test
python -m tools.bench report ../bench-test
```

`check` proves that every hidden test fails before the change, fails on a careless change, and passes on the right one. `run` uses a stand-in instead of a model. It costs nothing, and its numbers mean nothing. The report says so.

## Run it with a real agent

**This costs money.** You need an Anthropic API key and a container, such as Docker. Claude Code is the only client so far.

```sh
export ANTHROPIC_API_KEY=...
python -m tools.bench run ../bench-claude --client claude --model MODEL \
  --repeats 3 --cap 1 --budget-usd 30 --confirm-spend --wrap "YOUR CONTAINER COMMAND"
```

- `--cap` limits one run and `--budget-usd` limits the whole study. A run can pass its cap a little.
- The agent gets a shell. The container keeps it away from the hidden tests and your files. `--wrap` is the command that starts it. `{folder}`, `{work}` and `{home}` are replaced with the folders of each run. They must have the same paths inside, and the container needs Claude Code, the same Python with AgentNet's `mcp` extra, and the API key.
- We tested this with the real Claude Code and a scripted stand-in for the model, without a container.
- If you stop a study, run the same command again. It continues where it stopped.
- The dollar amounts are the client's own estimate. Compare them with your invoice.

## When may we say "lower cost"?

The report answers this by itself. It says yes only when all of these are true:

1. Every planned run is complete and has a cost.
2. There are at least 40 tasks. The twelve here are enough for a first look, not for a public claim.
3. Against `docs`, the whole 95% interval of the cost ratio is below 1.
4. AgentNet accepts at least as many changes, and the interval rules out a loss of more than 10 points.
5. Requests that need no document cost at most 10% more.

The plan gets a fingerprint before the first run. Publish it first, so that nobody can choose the results afterwards. A different plan, task or version of AgentNet needs a new folder.
