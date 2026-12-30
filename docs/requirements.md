# Trace a rule across services

An express order needs an alert after 45 minutes. The sender currently waits 60 minutes. Which service needs a change, and which service could see new traffic?

## Read the evidence

```sh
python -m agentnet -c examples/network.json sync
python -m agentnet -c examples/network.json discover SLA-3
python -m agentnet -c examples/network.json brief OPS-12 --as-of 2026-12-30
```

Discovery returns two quoted requirements with a source revision and line within the indexed segment. The first sets a 45-minute threshold. The second forbids duplicate messages. Use the ID and snapshot with `inspect` to read surrounding text. MCP exposes the same operation as `discover_requirements`.

The brief starts from OPS-12 and the approved SLA-3. It finds `signal_delay` in the orders service and follows `possible_event:orders.delay.v1` to `register_alerts` in the alerts service. Inspect [the producer](../examples/orders/dispatch.py) and [the subscription](../examples/alerts/worker.py). Check the broker configuration and actual handler before changing either service. Test the exact boundary, earlier deliveries, standard orders and repeated events.

## Resolve a conflict

```sh
python -m agentnet -c examples/conflict.json sync
python -m agentnet -c examples/conflict.json brief OPS-12 --as-of 2026-12-30
```

The [second configuration](../examples/conflict.json) binds a legacy 60-minute policy to the same ticket under a different field. Both policies are active on the example date. Expect `clarify` with both source IDs. Ask the owners to resolve which policy applies. Correct the reviewed scope or effective dates and sync again. A document merely present in the index has no approval authority.

Extraction recognizes English markers including must, shall, never, only and required in configured records. Conflict detection checks active, digest-matched rules for a matching sentence pattern with opposing obligations or different literal durations. Equivalent units such as 60 minutes and 1 hour compare equal. Overlapping fields also trigger review. Paraphrases, tables, qualifiers, statements split across segments and conditional exceptions can be missed or misread. Review the full source.

## Add a service

Start with [the network manifest](../examples/network.json). Keep the primary checkout under `root`. Add sibling Git checkouts using a map such as `"repositories": {"alerts": "../alerts"}`. Omit `allow_folder` for Git-only operation. Keep the config outside every checkout. The snapshot records each HEAD. Secondary IDs begin with `repo@alerts/`. Git subject links currently cover the primary checkout only.

Python import resolution stays inside a checkout. A cross-service edge requires separate repositories, a Python function calling `publish` and another calling `subscribe` with the same qualified literal topic as the first positional argument. Computed topics, runtime routing, and fan-outs over 256 pairs are skipped. This can miss real dependencies and can connect services using unrelated brokers. Inspect the path with the following command.

```sh
python -m agentnet -c examples/network.json impact repo/dispatch.py
```

## Explore an interactive graph

[Open the sample evidence graph](https://isaac-rnd.github.io/agentnet-context/graph.html). Select `signal_delay`, then `register_alerts`. The relationship list shows the direction and topic. Search for SLA-3 to return to the business requirement.

To export the same view locally, choose a new HTML file in a private location outside the indexed checkouts.

```sh
python -m agentnet -c examples/network.json sync
python -m agentnet -c examples/network.json graph src/OPS-12 ../evidence.html
```

Open the file in a browser. It runs offline. The view includes up to 60 nodes within four hops, the first 600 characters of each node and configured bindings between included records. A binding may be expired or out of scope. Always run a fresh brief before making a decision.

Treat the HTML as a copy of the underlying data. It can contain confidential source code, IDs and record text. An export cannot expire or be revoked when permissions change. Keep it out of Git and delete it when finished. The public demo is built from synthetic sources in a temporary directory.
