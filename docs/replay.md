# Three changes on public source releases

In one Codex session, AgentNet supplied the code context for three small feature changes over stdio MCP. All three changes passed their new acceptance checks. Across the patched projects, **1,366 upstream tests passed and one was skipped**. No changes were submitted to the upstream projects.

| Release | New behavior | Search rank | MCP calls | Upstream tests |
|---|---|---:|---:|---|
| [Humanize 4.11.0](https://github.com/python-humanize/humanize) | Opt into compact file sizes without whitespace | 1 | 3 | 621 passed |
| [More Itertools 10.5.0](https://github.com/more-itertools/more-itertools) | Lazily drop a short final chunk and reject incompatible options | 4 | 2 | 663 passed, 1 skipped, 8 warnings |
| [python-slugify 8.0.4](https://github.com/un33k/python-slugify) | Normalize a fallback when the resulting slug is empty | 3 | 4 | 82 passed |

## What the run measured

Each task used the project's published Python source distribution, the default hash encoder and a query that included the target function name. Rank counts all retrieved evidence entries before the primary function, including tests and continuations. MCP calls count discovery and inspection only. The agent also used shell tools to prepare inputs, apply changes and run tests. Neither setup nor the shell calls are included in that column.

Each new option was absent on the unmodified release. Each patch then passed its own acceptance script and the available upstream suite. The slugify archive omitted tests, so the run used the matching [v8.0.4 test file](https://github.com/un33k/python-slugify/blob/v8.0.4/test.py). Humanize required an extra test dependency for its warning configuration. See the [machine-readable results](releases.json).

These are original feature tasks on real packages. The same session designed the tasks, wrote the patches and checked the results. There was no blinded assessor, independent task selection, paid-client comparison or native control. The three examples exercise Python discovery and editing. They cannot establish cost savings, general success rates or Tree-sitter accuracy.

## Reproduce discovery and patch validation

Use an isolated disposable environment with Python 3.12 and no credentials. The download step obtains the three source archives and the additional test file, checking fixed SHA-256 digests. The evaluation executes third-party test code. Review it before running. The temporary directories isolate files only.

```sh
python -m pip install '.[mcp]' pytest==8.4.2 freezegun==1.5.5 coverage==7.18.1 text-unidecode==1.3
python tools/fetch_releases.py ../release-inputs
python tools/probe_releases.py ../release-inputs
python tools/eval_patches.py ../release-inputs
```

The [MCP probe](../tools/probe_releases.py) repeats the original retrieval queries. Add `--show` to view source excerpts on stderr. The [patch replay](../tools/eval_patches.py) applies the frozen edits to new copies, checks the pre-change failure and reruns the tests. Replaying a saved edit does not produce a new autonomous coding run. For an independent comparison, use the [paired trial protocol](evaluation.md) with fresh sessions and separate grading.
