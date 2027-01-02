# Share rules with your team

An approved rule is private to your computer at first. Share it, and your whole team works with the same rules. A pull request then shows when a change leaves an approved number.

You need at least one [approved rule with a linked number](start.md#4-approve-what-is-right).

## 1. Share a rule

Open **Rules** in `agentnet app` and choose **Share** next to the rule. Or run this in your own terminal:

```sh
agentnet share refund_window
```

AgentNet writes one file, `.agentnet/rules/refund_window.md`. It starts with the text that you approved, so everyone can read it. Commit it like any other file:

```sh
git add .agentnet/rules
git commit -m "Share the refund rule"
```

**Before you commit:** everyone who can read the repository can read this text. To keep the wording private, choose **Share only the number**, or run `agentnet share refund_window --only-number`. The file then holds the short name of the rule, the number, the place in the code, the owner and who approved it.

Some projects leave out every folder that starts with a dot. AgentNet tells you, and `git add -f` adds the file anyway.

## 2. What your colleagues get

They [install AgentNet](start.md#1-install) and pull the change. Their agents then receive the rule, and `agentnet check` compares it. They don't need access to the original page.

**A rule counts as it stands in the last commit.** If an agent edits the file without a commit, nothing changes. `agentnet check` tells you about the edit.

Only the computer that connects the original page notices when that page changes. The rule then pauses there until someone reviews it again.

## 3. Show it in every pull request

Add this file to your repository as `.github/workflows/business-rules.yml`:

```yaml
name: Business rules
on: pull_request
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: isaac-rnd/agentnet-context@main
```

To use a version that never changes, replace `main` with the ID of a commit.

Each pull request then gets a summary such as this one, and a note at the line of code:

| Approved | Before | Now | Where |
|---|---|---|---|
| 14 days | 14 days | 30 days | `shop/returns.py:1` |

- It compares every linked number with the code, and lists what the change touches.
- It uses the rules from **before** the change. So a change cannot loosen a rule and use it at the same time.
- It lists edits of rules, in this change and in the last 30 days.
- It uses no AI and no password, and it runs no code of your project.

By default it is a note and the pull request stays green. To stop a change that leaves an approved number, add this to the last step:

```yaml
        with:
          block: true
```

A number that cannot be found never stops a change. It stays in the summary until someone links it again.

**Other build servers** can run the same check. It needs only Git and Python:

```sh
agentnet check --base origin/main --head HEAD --markdown summary.md --receipt receipt.json
```

Add `--block` to fail. The receipt holds every result. Anyone with the same repository and version can create it again and compare.

## 4. Decide who may change a rule

Your review decides this, not AgentNet. On GitHub, name the owners in `.github/CODEOWNERS`:

```text
/.agentnet/ @your-org/finance
/.github/workflows/ @your-org/platform
```

Then turn on **Require review from Code Owners** for your main branch. Without that setting, the names are only a suggestion.

## See what a new number would touch

Next to a rule in the app, choose **What if?**, or run:

```sh
agentnet whatif refund_window 21
```

You get the code that has to change, the functions and tests that use it, and the pages and tickets that still say the old number. There may be more that AgentNet does not find. Nothing is changed.

## Give everyone a page to read

```sh
agentnet rulebook
```

This writes `rulebook.html`, one page with every approved rule: what the page says, what the code does, and who owns it. It opens in any browser, works offline and can be printed. In the app, choose **Save as rulebook page**.

![A rulebook page with the refund rule, the number on the page and the number in the code](rulebook.png)

## Stop sharing

Choose **Stop sharing** in the app, or run `agentnet share refund_window --stop`, and commit the change. Your own approval stays. **Withdraw** ends the rule for you and removes the shared file.

Git keeps old versions. Text that was committed once stays in the history.

## Good to know

- **This compares numbers.** A second function that ignores the rule goes unnoticed. Keep your tests and reviews.
- **The name of the person who approved is only text.** The proof is the review in your repository.
- **A repository can bring its own rules.** As with any file that agents read, look at `.agentnet/rules` before you work in a project that you don't trust.
