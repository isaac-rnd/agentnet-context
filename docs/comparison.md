# What did the graph improve?

On twelve questions about where something is defined, graph search found **12 of 12** targets in the first ten results. Word search found 9 and graph exploration found 10. Before version 1.5, all three found 9. Use graph search to locate a definition, and exploration to trace a dependency or see how a ticket reaches a test.

## Local retrieval on upstream source

| Python source | Indexed files | Nodes | Lexical hits | Graph hits | Explore hits |
|---|---:|---:|---:|---:|---:|
| Flask 3.1.1 | 25 | 458 | 1/4 | 4/4 | 2/4 |
| Jinja2 3.1.6 | 25 | 884 | 4/4 | 4/4 | 4/4 |
| pytest 8.4.2 | 72 | 2,227 | 4/4 | 4/4 | 4/4 |

Word search missed Flask request dispatch, cookie session restoration and static file cache lifetime. The exact function ranked first 9 times with word search, 10 with graph search and 5 with exploration. Exploration got worse at first place: it was 6 before. More files are indexed than before because a file that mentions a password is no longer left out. This small, author-selected set measures definition lookup. It cannot establish how often a coding agent will produce an acceptable patch.

[Read every question, target and rank](large.json). The script checks source archive digests, indexes each src directory separately with the default hash encoder and gives each query a 6,000-unit response budget. A hit requires the pinned file, definition line and symbol, including a continuation of that symbol. Null means absent from the first ten returned rows. Use Python 3.12 and download the source archives from [Flask](https://pypi.org/project/Flask/3.1.1/#files), [Jinja2](https://pypi.org/project/Jinja2/3.1.6/#files) and [pytest](https://pypi.org/project/pytest/8.4.2/#files) into one directory.

```sh
python tools/eval_large.py /path/to/archives > local.json
diff -u docs/large.json local.json
```

## External coding agents on SWE-bench Verified

These independent submissions used Claude Opus 4.5. **None used AgentNet.** We compared the published boolean outcomes on the same 500 tasks across 12 repositories. We did not rerun the agents. Settings, effort, validation and submission dates differ. The archive has complete outcomes for these entries. Usage data varies by submission.

| Submission | Resolved | Rate |
|---|---:|---:|
| [live-SWE-agent](https://github.com/SWE-bench/experiments/tree/958de2dd2178acf9abb85b9ec70146de16119ac8/evaluation/verified/20251215_livesweagent_claude-opus-4-5) | 396 | 79.2% |
| [OpenHands](https://github.com/SWE-bench/experiments/tree/958de2dd2178acf9abb85b9ec70146de16119ac8/evaluation/verified/20251127_openhands_claude-opus-4-5) | 388 | 77.6% |
| [mini-SWE-agent](https://github.com/SWE-bench/experiments/tree/958de2dd2178acf9abb85b9ec70146de16119ac8/evaluation/verified/20251124_mini-v1.16.0_claude-opus-4-5-20251101) | 372 | 74.4% |

OpenHands and live-SWE-agent both resolved 378 tasks. OpenHands alone resolved 10 and live-SWE-agent alone resolved 18. Both missed 94. This is why a paired comparison should count regressions alongside newly solved tasks.

[View all pairs and repository counts](verified.json). Reproduce using the four files below from the [pinned SWE-bench experiments archive](https://github.com/SWE-bench/experiments/tree/958de2dd2178acf9abb85b9ec70146de16119ac8). The script checks input digests, rejects duplicate keys, counts missing IDs as unresolved and excludes rows outside the reference set.

```sh
git clone --filter=blob:none --no-checkout https://github.com/SWE-bench/experiments.git experiments
git -C experiments checkout 958de2dd2178acf9abb85b9ec70146de16119ac8 -- \
  data/verified.txt \
  evaluation/verified/20251127_openhands_claude-opus-4-5/_stats/resolved.json \
  evaluation/verified/20251124_mini-v1.16.0_claude-opus-4-5-20251101/_stats/resolved.json \
  evaluation/verified/20251215_livesweagent_claude-opus-4-5/_stats/resolved.json
python tools/compare_verified.py experiments > external.json
diff -u docs/verified.json external.json
```

For an AgentNet cost claim, run [paired client trials](evaluation.md#set-up-paired-client-runs) with acceptance checks and real usage receipts. Neither comparison above measures changes to Claude Code or Copilot billing.
