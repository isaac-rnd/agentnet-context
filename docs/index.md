# From a ticket to the code that matters

AgentNet Context helps Claude Code and GitHub Copilot find the business rule, implementation and tests behind a change. Explore a working example on your machine with Python 3.11+, SQLite FTS5 and Git.

[Install AgentNet, onboard your project and connect your editor](start.md).

[Trace policy drift across three repositories](intelligence.md) and prepare the next reads.

[Choose a retrieval strategy automatically](routing.md) and pass only changed evidence on a follow-up.

[Choose regression cases and prepare a pull request summary](regression.md) from observed results.

[Inspect a failing patch in the browser](https://isaac-rnd.github.io/agentnet-context/changes.html) or [run the business checks locally](behavior.md).

[Connect your coding client](clients.md) and [measure cost per independently accepted patch](measurement.md).

[Try the ticket dashboard](https://isaac-rnd.github.io/agentnet-context/dashboard.html) or [review a changed policy locally](workspace.md#review-a-policy-in-the-dashboard).

[Explore the Java and TypeScript graph](https://isaac-rnd.github.io/agentnet-context/links.html) or [follow its walkthrough](mapping.md).

[Follow a policy change](decisions.md) and review cited links from a local model.

[See the results of three open-source coding tasks](replay.md) and replay the checks.

[Compare search modes and 500 archived agent tasks](comparison.md).

## Run the offline demo

```sh
git clone https://github.com/isaac-rnd/agentnet-context.git
cd agentnet-context
python demo.py
```

The demo runs on temporary files. Watch what happens when the approved returns policy changes. The same request now needs human review. In the shipping example, the engine also finds a likely function even when the ticket uses different words.

## Ask for a specific change

```sh
python -m agentnet -c examples/semantic.json sync
python -m agentnet -c examples/semantic.json brief SHP-8 --as-of 2026-12-30
```

Look for the 45-minute express threshold and the candidate symbol `delivery_overdue`. A semantic match is a lead to investigate. An approved policy needs an owner, a reviewed digest, a matching scope and an effective date.

| Response | Next step |
|---|---|
| inspect | Read the evidence, implement the change and run tests. |
| unmapped | Verify the candidate or search for another implementation. |
| clarify | Ask the rule owner to resolve missing or conflicting evidence. |
| incomplete | Increase the budget or split a long source. |

## Follow an event across services

[Open the interactive graph](https://isaac-rnd.github.io/agentnet-context/graph.html) or [trace an alert from a policy to a publisher and its subscriber](requirements.md). Then activate a conflicting rule and see why the agent should stop.

## Connect a repository

Create a private directory outside your checkout. Keep the resulting SQLite database accessible only to the operator. Use a project with at least one Git commit.

```sh
python -m agentnet -c ../private/project.json init /absolute/path/to/repository
python -m agentnet -c ../private/project.json sync
python -m agentnet -c ../private/project.json search "retry timeout"
```

Add [business records and rules](connectors.md), then [connect your coding client](clients.md). Read the [trust model](architecture.md#trust-and-privacy) before indexing sensitive information.
