# Changelog

## 1.7.0 · Share rules with your team

- **Share an approved rule** as a readable file in your repository. Your colleagues and their agents use it without access to the original page. You can leave the wording out and share only the number. [See the steps](docs/team.md).
- **See it in every pull request.** A GitHub action shows which approved numbers a change touches, before and after, and marks the line. It uses no AI and judges a change by the rules from before it. It can also stop a change.
- **A rule counts as it stands in the last commit.** An agent that edits the file changes nothing until someone commits it, and the pull request then shows the edit.
- **`agentnet whatif refund_window 21`** lists the code, tests and pages that a new number would touch.
- **`agentnet rulebook`** writes one page with every approved rule, for people who don't read code.
- A number that was renamed or moved can be linked again in the app. The new place replaces the old one.

## 1.6.0 · Link a rule to its number

- **Your agent suggests, you approve.** Say "Link our rules to the code". Your agent finds the line for each sentence, AgentNet checks that both exist, and you decide on one clear card. [See the steps](docs/start.md#3-let-your-agent-find-the-numbers).
- **Or choose the number yourself** in `agentnet app`.
- **`agentnet check`** compares every approved number with the code. It uses no AI, no network and no index of the code.
- **`agentnet start policy.docx`** sets up a project with one document and connects your agents.
- **`agentnet agents add claude --check-edits`** tells Claude Code right after an edit that leaves an approved number.
- **Withdraw a rule** in the app or with `agentnet withdraw NAME`.
- The check now reads far more numbers: constants, arguments, class fields, dictionary items, settings files, and numbers in text such as `'10 years'`. Units are converted.
- A number check from an earlier version keeps working. Link the number again to get the new one.
- A new MCP tool, `link_rules`, stores suggestions. It is the only tool that writes anything, and it cannot approve.
- Fixed: `agentnet add` showed an error in the terminal although the file was added.
- Fixed: one unusual assignment could hide a whole JavaScript file.

## 1.5.0 · Connected context

**After you upgrade:** run the installer again with `--agents`, then restart your agents. The first sync reads the whole project again.

- [One page for everything](docs/start.md). `agentnet app` connects services, takes documents, shows why things are linked, and lets you approve rules.
- **Fewer wrong rules.** A question that had nothing to do with your rules used to receive all of them. It now receives none. A weak match gives only the name of a rule.
- **More of the right code.** Pages, tickets, tests, past changes and functions are now linked, each with a reason. For [867 real changes](docs/evaluation.md#real-change-requests), answers named a function that was then edited 364 times, up from 158.
- **JavaScript and TypeScript are read properly.** Methods, arrow functions, React components, routes and tests are found in .js, .jsx, .mjs, .cjs, .ts and .tsx files, and their calls are linked. Before, most of them were missing. Number checks work there too. Go methods and Rust `pub fn` are also found.
- **Links across services.** The address of a Confluence page in a Jira ticket links the two. A page that names a file leads to its code.
- **Connect with less typing.** `agentnet connect SERVICE --list` shows what your token can read, and `agentnet doctor` tests every step. Bitbucket pull requests can be connected as a whole.
- **Connector fixes.** A first GitHub sync could return nothing. An expired Jira token looked like an empty project. A temporary GitHub limit removed pages. A certificate problem was reported as a token problem. Company proxies are supported.
- A badly formatted token could be repeated in an error that was saved on your computer. It is now deleted on the next sync, which tells you to replace the token.
- A Python file that mentions a password is no longer left out. Only the value is hidden.
- PDF files keep their headings, so one section can be approved. **Rules from a PDF ask for a new review.**
- Drop several files at once. Two files with the same name and another format no longer collide.
- Rules can be approved without code, and show who approved them.
- When a page may hold a rule that nobody approved, the answer names the page.
- Checks follow a number that is named once at the top of a file.
- Answers over MCP are shorter. Commands answer in sentences in a terminal, and in JSON for programs.
- Two programs that save at the same time no longer lose an approval.
- A [benchmark](docs/benchmark.md) for the cost of an accepted change. It has not been run with a real model, so we claim no savings.

**Also new since 1.4.0**


- New, shorter [README](README.md), [setup guide](docs/start.md) and [documents guide](docs/connectors.md). Advanced material moved to its own pages.
- Commands find your project from the folder you are in, so you no longer need `-p` or `-c`.
- The installer makes the `agentnet` command available, includes PDF support and prints the next steps.
- [Team notes](docs/connectors.md#write-a-reason-down-once) keep a reason with the rule, function or ticket it explains. They work with connected sources, survive a rebuilt index, can be shared through Git, and are held back when their rule changes.
- [Connect Claude Code, Codex and GitHub Copilot CLI with one command](docs/start.md#connect-claude-code-codex-and-copilot). `agentnet agents add` uses each agent's own settings commands, checks the result, and can be undone.
- Connected agents read local edits before the next answer without a watcher or network access. Fetched pages keep their original deadline.
- [Find rules in your documents and approve them on a local screen](docs/connectors.md#find-and-approve-rules). Each proposal shows the exact quote, its reason and owner, the code it may govern, pages that disagree, and any number that differs from the code.
- Approved rules can govern code directly. A question without a ticket now returns the reviewed rule, and whether the code matches it.
- When one page holds several approved rules, a question without a ticket now returns the rule it is about, not the last one approved.
- Any document can hold a rule once a person reviews and pins its text. Chat, tickets and pull requests still cannot.
- [Connect a whole Confluence space, Jira project, GitHub or GitLab repository, or Guru collection](docs/connectors.md#connect-a-whole-space-or-project) with one command. The first sync reads everything. Later syncs fetch what changed.
- A failing collection no longer blocks the workspace, and agents can keep reading while collections are fetched. Lost access removes the data.
- Ask about a connected ticket before anyone has reviewed a rule for it. The plan names related pages and likely code, and says that nothing governs yet.
- Scoped Atlassian tokens work through the `cloud_id` setting, for collections and for single records.
- [Add Markdown, text, HTML, Word and PDF files](docs/connectors.md#add-your-own-files) with one command. Word and HTML need no extra packages. PDF uses the optional files extra and runs in a separate process.
- Keep headings, tables, lists, links, dates, statuses and code from Confluence, Jira, Guru, Teams and SharePoint. Struck-through, deleted and hidden text is left out and reported in notes.
- [Bind a rule to one section](docs/advanced-sources.md#bind-a-rule-to-one-section) of a long policy. Edits outside that section no longer pause it.
- **Review after upgrading.** Text extracted from Confluence, Jira, Guru, Teams, SharePoint and local HTML changes, so its digest changes too. Affected rules ask for a new review. Markdown, GitHub, GitLab and Bitbucket records keep their digests.

## 1.4.0 · Adaptive Context Intelligence

- Run [assist](docs/adaptive.md) before a model request. Choose a native file read, a scoped ticket brief, a provisional plan or clarification. Limit delivery by available context and task type.
- Use adaptive_context over MCP, the optional --adaptive ticket hook or the updated Copilot profile. Retain a fingerprint to omit unchanged evidence after a fresh authorization check.
- Keep stable policy text first in --prompt output. Return primary checkout paths separately from graph identifiers.
- Reproduce the synthetic three-repository benchmark and the 30-task offline routing replay. See [measurements and limits](docs/adaptive.md#cost-target-and-baseline).
- Reinstall the CLI and matching VSIX, run sync and review fresh client exports. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/0990fd7d9411e048bf3e47012accaac74da93a04/docs).

## 1.3.0 · Autonomous repository intelligence

- [Discover rules and contracts](docs/repository.md) after onboarding. New private manifests include relevant Git subjects. Set discover_history to false to disable subject discovery.
- Reconcile literal HTTP, event and SQL references on refresh. Plan edits under a model context allowance, inspect likely tests and share a snapshot-bound handoff across local MCP clients.
- Return complete single-symbol extracts when available within the response budget. Add a Codex TOML preview, standalone host probes and a paired usage dashboard.
- Reinstall the CLI and VSIX, sync existing projects and refresh client configurations. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/880d24e4c68b6754ffdb95490847104aca43d926/docs).

## 1.2.0 · Context compression and autonomous verification

- [Inspect focused context](docs/verification.md) with exact groups of reviewed cases, predicted source and test excerpts, and the current policy. The opt-in --focus Claude hook can now send reviewed examples and excerpts. Review your integration before upgrading.
- [Try the mutation experiment](https://isaac-rnd.github.io/agentnet-context/verify.html) and discover missing boundary cases.
- Extend staged preflight to restricted Java and TypeScript predicates with the optional syntax extra. Export JSON test vectors across languages.
- Analyze Claude Code and Codex JSONL locally. Add single-turn Codex usage to paired blind trials. Client charges and real-world savings remain unverified.
- Reinstall the CLI and VSIX and refresh your index. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/6592104970288ac11192750f1e507cbfc57b14da/docs).

## 1.1.0 · Patch preflight

- [Check staged Python decisions](docs/preflight.md) against reviewed policy examples through the CLI, VS Code or a read-only MCP tool.
- Generate a bounded draft from input domains. Review the clean baseline, then inspect the first failure, compare a nearby passing input and export a regression test.
- [Try the interactive example](https://isaac-rnd.github.io/agentnet-context/patch.html) with 112 synthetic returns and a corrected patch. Unsupported or uncovered changes prevent a pass.
- Reinstall the runtime and VSIX, then sync your manifests. Existing unbound Behavior Diff tables still work. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/ca00fb5efb76421d98efe852a48692f59c253153/docs).

## 1.0.0 · Developer experience and production readiness

- [Install and index](docs/start.md) in one invocation. Run continuous refresh with event detection or polling.
- Publish a [launch page and captioned walkthroughs](https://isaac-rnd.github.io/agentnet-context/#walkthroughs) for the evidence graph and Behavior Diff.
- Package a VS Code extension, Claude Code hook, Copilot profile and a local connector access console with suspension and timed access.
- [Prepare matched trials](docs/measurement.md) on three pinned Python releases. Verify offline before spending client credits. Live host and billing validation remain outstanding.
- The Python module entry point now propagates command exit codes. Reinstall and sync existing manifests. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/50b215b0ca8ec1a5135a6cbe49fbcbf7092cf470/docs).

## 0.9.0 · Autonomous context intelligence · Developer preview

- Add [bounded prefetching, outcome feedback, service impact, expiring team decisions and drift checks](docs/intelligence.md).
- [Join local OTLP telemetry with blind patch grades](docs/measurement.md) and optional actual charges. Tests use synthetic data. No live savings claim.
- Reinstall and sync each workspace. Automatic prefetch and feedback are opt-in. Existing CLI defaults remain unchanged. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/3155bbe5ba7bce1705bf79b9ce2e6b977ba41a5a/docs).

## 0.8.0 · Context and cost optimization · Developer preview

- Add [task routing, scoped delta receipts and repeated-read hints](docs/routing.md) for CLI and MCP. Ask a focused question about ambiguous scope, competing rules or unresolved cases.
- [Select regression cases](docs/regression.md) that catch previously observed faults. Preserve required cases and flag incomplete coverage.
- Preview and download a redacted Markdown summary in [Behavior Diff](https://isaac-rnd.github.io/agentnet-context/changes.html), or generate it via CLI or MCP. Optional CLI usage totals come from an operator-selected ledger pair.
- Reinstall and run sync once for each workspace. Existing retrieval commands keep their defaults. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/2bd1cdf332974db35c6ec2bbe28681948aae8ab3/docs).

## 0.7.0 · Business-aware coding · Developer preview

- Review decision tables, request implementation and test excerpts in one brief and [compare observed behavior](docs/behavior.md) against policy. The optional behavior_diff MCP tool reads operator-selected files only.
- Open [Behavior Diff](https://isaac-rnd.github.io/agentnet-context/changes.html) in the dashboard, preview [client configuration](docs/clients.md) and test the local MCP server.
- Compare opt-in usage projections in the [accepted-change ledger](docs/ledger.md). Paid charges, estimates and AI units stay separate.
- Existing briefs and standard MCP tool lists remain compatible. Reinstall, then sync each workspace. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/78c98ffd7f5bba30c8eb36ed665a38f56b973ca9/docs).

## 0.6.0 · Developer preview

- Add [incremental SharePoint and GitHub reads](docs/advanced-sources.md#incremental-sharepoint-and-github-reads) with bounded pagination, transactional cursors and deletion tracking.
- Explore ranked paths and local communities. Keep opt-in [private ticket handovers](docs/workspace.md) across sessions.
- Export a private [developer dashboard](docs/workspace.md#review-a-policy-in-the-dashboard) with graph navigation, revision review and retrieval diagnostics. Apply reviewed revisions to a separate manifest through the CLI.
- Compare [definition lookup and external agent results](docs/comparison.md). Recognize production modules under _pytest as implementation code.

### Migrating from 0.5

Reinstall and sync once. Existing configurations retain direct reads. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/a0e32798962a490bd85a1a1133790e9483fce9bc/docs).

## 0.5.0 · Developer preview

- Add optional Tree-sitter analysis for Java, JavaScript, TypeScript, TSX and Go with reusable syntax summaries.
- Keep bounded local decision history and inspect cited relationship proposals from an optional local Ollama model. See [the guide](docs/decisions.md).
- Refresh on [filesystem events and signed GitHub notifications](docs/advanced-sources.md#background-refresh) with periodic reconciliation.
- Publish [three open-source coding tasks](docs/replay.md) with pinned inputs, MCP retrieval ranks and patch validation.

### Migrating from 0.4

Reinstall and run sync. Existing manifests keep the built-in parser, with history and local chat disabled. Add decision_timeline and extract_links to restricted MCP tool lists only where needed. [Previous documentation](https://github.com/isaac-rnd/agentnet-context/tree/89cbb3d4e3cf23f1719d38b78813a8d46bf6ab89/docs).

## 0.4.0 · Developer preview

- Map individual requirements to provisional implementations with scores, ambiguity checks and possible test callers. Try the [interactive example](docs/mapping.md).
- Resolve selected Java static calls and TypeScript imports across files.
- Optionally bind remote records to a delegated user, cap the access lifetime and clear indexed content on a failed upstream read.
- Add a reproducible [response-size comparison](docs/evaluation.md#compare-returned-context-in-v04) and a separate review and billing workflow for real client trials.

### Migrating from 0.3

Reinstall and sync every index once. Review Java and TypeScript paths because symbol boundaries and import matching have changed. Add map_requirements to restricted client tool lists. The [v0.3 guides](https://github.com/isaac-rnd/agentnet-context/tree/c9d3222be2cff4322868c073656858fd460c0f41/docs) remain available.

## 0.3.0 · Developer preview

- Discover quoted requirements from configured records via CLI and MCP. Check active policies for possible conflicting durations and obligations.
- Index multiple Git checkouts and trace possible Python event dependencies. Try the [two-service example](docs/requirements.md).
- Revalidate eligible remote records with ETags and optionally enforce expiring local grants.
- Export an offline interactive graph from one evidence ID. Browse the synthetic example on GitHub Pages.
- Prepare matched local Git checkouts for Claude Code and Copilot trials and [score the results](docs/evaluation.md).
- Keep the scanner and store discoverable when indexing AgentNet itself.
- Publish the guides from Git on each push to main.

### Migrating from 0.2

Reinstall from source and sync once to rebuild. Existing single-root manifests remain valid. Add discover_requirements to a restricted client tool list to enable discovery. Review the [previous guides](https://github.com/isaac-rnd/agentnet-context/tree/ef5b3e7c073ed13d3fe44f8eae199acbbacc04cb/docs) for v0.2.

## 0.2.0 · 30 December 2026

First public developer preview of AgentNet Context.

- New compact encoder, training command and reproducible vocabulary probe. Inference works with the Python standard library.
- Batched local Ollama and llama.cpp adapters, query and document prefixes, response checks and model-aware cache invalidation.
- Stronger static links for Python imports, aliases, shadowed names and literal environment settings. Git file links now include tests and documentation.
- Rank provenance, suggested implementation-to-test and setting paths, and a shipping example with no explicit ticket-to-code link.
- Rule bindings must use lists of configured ticket IDs. A string that formerly allowed a substring match now fails validation.

### Migrating from 0.1

Existing hash and llama.cpp configs retain their defaults. Run sync to rebuild the index. Recheck issuer, scope and digest before approving new source revisions. If your local embedding server returns a single vector without an index, use an endpoint that supports indexed batch responses or configure the Ollama adapter. The command remains agentnet and the distribution remains agentnet-context.

## 0.1.0 · Local prototype

Initial Git and record indexing, scoped business rules, graph and vector retrieval, token budgets and four read-only MCP tools.
