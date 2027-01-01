# Demos and advanced features

Try AgentNet without a project of your own. Every demo here uses made-up data and runs on your computer. You need Python 3.11 or newer and Git.

```sh
git clone https://github.com/isaac-rnd/agentnet-context.git
cd agentnet-context
```

| Run this | What you will see |
|---|---|
| `python demo.py` | An approved returns policy changes, and AgentNet stops until someone reviews it |
| `python tools/demo_behavior.py` | A patch passes its test but gives one customer the wrong result |
| `python tools/demo_preflight.py` | Six mistakes checked before they are committed |
| `python tools/demo_blueprint.py` | One refund followed through an HTTP call, a database table and an event |
| `python tools/demo_verification.py` | Missing test cases found by changing a policy on purpose |

You can also open the finished demos in your browser: [evidence graph](https://isaac-rnd.github.io/agentnet-context/graph.html), [patch check](https://isaac-rnd.github.io/agentnet-context/patch.html), [wrong result for one customer](https://isaac-rnd.github.io/agentnet-context/changes.html), [missing tests](https://isaac-rnd.github.io/agentnet-context/verify.html), [policy dashboard](https://isaac-rnd.github.io/agentnet-context/dashboard.html), [Java and TypeScript graph](https://isaac-rnd.github.io/agentnet-context/links.html).

## Compare a rule with three repositories

```sh
python -m agentnet -c examples/autonomous.json sync
python -m agentnet -c examples/autonomous.json assist OPS-12
```

The policy says 45 minutes and the code says 60. The answer also names the two other services that receive the alert.

## Ask for a specific change

```sh
python -m agentnet -c examples/semantic.json sync
python -m agentnet -c examples/semantic.json brief SHP-8 --as-of 2026-12-30
```

Look for the 45-minute express limit and the function `delivery_overdue`. The ticket uses different words from the code, so the match is a lead to check, not a fact.

## Explore the index

```sh
python -m agentnet -c examples/agentnet.json sync
python -m agentnet -c examples/agentnet.json search "return window"
python -m agentnet -c examples/agentnet.json brief RET-42 --scope '{"product":"shop"}' --as-of 2026-12-30
python -m agentnet -c examples/agentnet.json impact repo/returns.py
```

The quotes around the JSON work in Bash and in PowerShell 7.3 or newer.

## What each status means

| Status | What to do |
|---|---|
| inspect | Read the evidence, make the change and run the tests |
| provisional | Nothing here is approved. Confirm it with the owner first |
| clarify | Answer the question, or ask the rule's owner |
| unmapped | A rule applies, but no code was linked to it. Search further |
| incomplete | The answer did not fit. Raise the budget or split a long document |
| review | Check the possible side effects yourself |
| bypass | A small local edit. No rule was checked |

## Guides to advanced features

**Plan and check changes**

- [Choose how much context to send](adaptive.md)
- [Plan a change across a repository](repository.md)
- [Check a staged patch](preflight.md) and [find missing tests](verification.md)
- [Compare behavior before and after](behavior.md) and [pick regression tests](regression.md)

**Follow rules and history**

- [Follow a 45-minute rule across three repositories](intelligence.md)
- [Trace a rule across services](requirements.md) and [from business words to code](mapping.md)
- [Decision history](decisions.md) and [the policy dashboard](workspace.md)

**Measure and tune**

- [Measure a task](evaluation.md), [compare agents](measurement.md) and [track usage](ledger.md)
- [Search modes compared](comparison.md), [routing](routing.md) and [open-source trials](replay.md)
- [Use local models](embeddings.md)

**Configure**

- [Advanced setup](advanced-setup.md), [advanced sources](advanced-sources.md) and [every agent tool](clients.md)
- [How it works, privacy and limits](architecture.md)
