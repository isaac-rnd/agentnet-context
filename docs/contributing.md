# How we ship changes

The guides describe the current main branch. Each feature ships with its example, limitations and a regression test. The [changelog](../CHANGELOG.md) records changes in behavior and any migration steps. For an older build, use the guides at the corresponding Git revision.

## Before coding

1. Describe a real task using synthetic data. Write down what should happen and when AgentNet should ask for clarification.
2. Decide which sources are authoritative, what gets stored and what must happen if a record changes or access expires.
3. Add the expected command and output to the relevant guide. Keep planned features out of the list of available commands.

## Before merging

Update the code, test, example, guide and changelog together. For a new guide, register it in the navigation in `tools/build_docs.py`. Include the failure case and the upgrade path. Review the [pull request checklist](../.github/pull_request_template.md).

```sh
python -m unittest discover -v
python demo.py
python -m pip install pypandoc_binary
python tools/build_docs.py
python -m http.server 8000 --bind 127.0.0.1 --directory site
```

Open the local site at port 8000. A system installation of Pandoc also works. The builder validates local Markdown targets and heading links. CI also opens every page at phone and desktop widths and exercises graph navigation in Chrome using Playwright. It only publishes the listed guides and their designated assets. Keep credentials, real customer examples, local databases and logs out of the repository.

## After merging

The [documentation workflow](https://github.com/isaac-rnd/agentnet-context/actions/workflows/pages.yml) builds on pull requests and deploys from main. Check the published version and try the changed example. If a correction is needed, change the source guide in Git. Generated HTML is disposable.
