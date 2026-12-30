# What did the graph improve?

On twelve symbol lookup questions, all three modes found **9 of 12** targets in the first ten results. Lexical search was strongest at rank one. Start with lexical search when locating a specific definition. Use graph exploration when you need to trace a dependency or see how a ticket reaches a test.

## Local retrieval on upstream source

| Python source | Indexed files | Nodes | Lexical hits | Graph hits | Explore hits |
|---|---:|---:|---:|---:|---:|
| Flask 3.1.1 | 25 | 458 | 1/4 | 1/4 | 1/4 |
| Jinja2 3.1.6 | 22 | 724 | 4/4 | 4/4 | 4/4 |
| pytest 8.4.2 | 71 | 2,200 | 4/4 | 4/4 | 4/4 |

The three shared misses were Flask request dispatch, cookie session restoration and static file cache lifetime. All targets were present in the index. Across twelve questions, the exact function ranked first 9 times with lexical, 8 with graph search and 6 with personalized PageRank. This small, author-selected set measures definition lookup. It cannot establish how often a coding agent will produce an acceptable patch.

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
