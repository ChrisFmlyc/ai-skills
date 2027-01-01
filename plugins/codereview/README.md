# codereview — review findings, fixed or answered

Two skills for working code review findings on a GitHub Pull Request (PR) or a GitLab merge request (MR):

- `/codereview:fix` — give it a block of findings from CodeRabbit, Greptile, or any other coding agent. It splits the block into separate findings, runs one subagent per finding, and each finding ends up either fixed in code and committed, or answered on GitHub or GitLab with a comment and the thread closed. On GitLab, a Wiz Code false positive is also recorded in the repository's `.wiz` file. Other problems its subagents notice are left as they are and listed in the report. It never pushes.
- `/codereview:loop` — the hands-off wrapper, for a PR or MR into the repository's default branch. It waits until every review bot on the PR has reviewed the latest push, collects the open findings, hands them to `/codereview:fix`, closes out any thread the agent left open, pushes, and cycles until the PR has no open findings left. It does no fixing itself.

`/codereview:fix` can be invoked by you, by an agent, or by `/codereview:loop`. It does not go looking for findings — something hands it the text.

`/codereview:loop` pushes and posts on your behalf, so it starts only two ways: you type `/codereview:loop`, or a driving skill **you** invoked delegates to it as one of its steps (`/spades:loop` Stage 7 is the reference case — your invocation of the driver is what carries the authorization down). It never fires on its own initiative just because a PR happens to have review comments on it.

## What it works with

Three things differ from one repository to the next, and each is chosen on its own: the host, the code review bot and the security tool. Neither tool has to be there, and a repository often has one of each, such as CodeRabbit with Wiz Code.

| | Option | What the skills do |
|---|---|---|
| Host | GitHub | Both skills run, through `gh`. GitHub marks which accounts are bots. |
| | GitLab | Both skills run, through `glab`. You list the tools' accounts ([GitHub and GitLab](#github-and-gitlab)). |
| | No PR or MR | `/codereview:fix` fixes findings pasted from a tool's command-line review, and reports the ones it would have answered on a thread. It reads the base branch from `origin`, so the repository needs that remote. `/codereview:loop` has no review to wait for. |
| Code review bot | CodeRabbit, Greptile, GitLab Duo or any other | Each finding is fixed in code or answered on its thread. |
| Security tool | Wiz Code | Each finding is fixed or answered like a review bot's. On GitLab a false positive is also recorded in `.wiz` ([Wiz Code false positives](#wiz-code-false-positives)). On GitHub it is not. |
| | GitHub Advanced Security | On GitHub its threads are handled like any bot's. Nothing dismisses the code scanning alert behind a thread. |
| | Azure DevOps Advanced Security | Not supported. It works on Azure Repos, and the skills drive only GitHub and GitLab. |

## Which PRs get a bot review

A change is reviewed once, on the PR or MR that takes it into the repository's default branch. With a `staging` branch between the two, that is the PR from `staging` into `main`; a feature branch's PR into `staging` gets no bot review.

`/codereview:loop` runs on a PR into the default branch. Started on any other, it reports that no review is due and ends: it waits for nothing and never posts a review request, since a command such as `@coderabbitai review` would start the review the bot's configuration leaves out. `/codereview:fix` has no such rule. It works whatever findings it is handed, on any branch.

Each bot decides for itself which PRs it reviews without being asked, so its own configuration file has to say the same:

| Bot | File | Setting |
|---|---|---|
| CodeRabbit | `.coderabbit.yaml` | It reviews PRs into the default branch, and into every branch `reviews.auto_review.base_branches` lists. Leave that key out. |
| Greptile | `.greptile/config.json` | It reviews PRs into every branch unless `includeBranches` lists the ones to review. List the default branch alone. |
| Any other | The bot's own file or settings page | Limit its automatic reviews to PRs into the default branch. |

CodeRabbit reads its file from the PR's own branch when the PR comes from the same repository and an author it trusts, and Greptile reads its file from the PR's source branch, all but its `autoApprove` policy, which comes from the base branch. Such a branch, cut before the file changed, keeps the old rule until the base is merged into it. For a PR from a fork or from an author it does not trust, CodeRabbit reads the file at the PR's base commit.

## GitHub and GitLab

Both skills work the same way on either host. GitHub goes through `gh`; GitLab goes through `glab`, where review threads are MR discussions and every API call names the MR's host, target project and number. A link with `/-/merge_requests/` in it, or an `origin` whose host contains `gitlab`, selects GitLab; pass the MR link for a GitLab instance on any other host. GitLab nests projects in groups, so the checks that `origin` is the MR's project compare the whole path after the host, not just the last `owner/name`.

GitLab marks no account as a review bot — CodeRabbit, Greptile and others post as whatever account their installer set up — so on GitLab the skills touch only the accounts you list, a security tool's included. Pass them with the MR link, to `/codereview:loop` or to `/codereview:fix` called on its own, or keep them in `.codereview.yml` on the project's default branch (read there through the API, never from the MR's own branch):

```
/codereview:loop https://gitlab.example.com/acme/app/-/merge_requests/7 --bots acme-coderabbit:coderabbit,acme-wiz:wiz
```

```yaml
gitlab:
  review_bots:
    - username: acme-coderabbit
      kind: coderabbit   # coderabbit | greptile | wiz | duo | generic
```

Each kind has an adapter for how the loop knows that bot has finished reviewing the latest push: CodeRabbit's commit status, Greptile's summary naming the head commit, Wiz Code's scanner statuses, or, for GitLab Duo and anything else, its newest note settling. Every other author is a person, and their threads are left alone. [`skills/loop/reference/gitlab-bots.md`](skills/loop/reference/gitlab-bots.md) has the details. A draft MR into the default branch stops the loop, because the bots skip drafts.

A bot that pauses, skips or fails a push, hits a rate limit, or says nothing about it is not left to time out. On GitHub and GitLab alike, the loop waits out any limit the bot states, then asks it once for one review of the latest commit with its one-off command, such as `@coderabbitai review` or `@greptileai review`. The request is always incremental, reviewing only what changed since the bot's last review. A bot with no such command, Wiz Code among them, is left to the loop's 30-minute deadline. The loop never asks for a full review or resumes a bot's automatic reviews, both of which are yours to do, and never sends a bot a command that pauses, resolves, approves or writes code. [`skills/loop/reference/paused-reviews.md`](skills/loop/reference/paused-reviews.md) has the details.

A push the remote rejects — a GitLab push rule, a lapsed SAML SSO session, a protected branch, GitHub push protection — stops the loop with the remote's message; the branch is never rewritten to get past it.

## Wiz Code false positives

Wiz Code keeps counting a finding after its thread is answered and resolved. Its commit status on the head stays `failed`, and on GitLab that makes the MR's pipeline read `failed` when every CI job passed. So when a subagent has checked a Wiz finding against the code and found it wrong about what the code does, `/codereview:fix` also records it in `.wiz`, Wiz's exceptions file at the repo root:

```yaml
ignore:
  sast:
    <rule ID>:
      # (ai-skills:fix) <the finding's title>: <why it is wrong about the code>
      /<path from the repo root>:
        reason: FALSE_POSITIVE
```

Each entry is one rule ID on one exact file, in a commit of its own, and the report lists it. An existing `.wiz` keeps every line it had, and one the skill cannot edit safely is left alone with a WARNING. A finding that is real but not being fixed is your decision: it is answered on its thread and never marked.

List Wiz's GitLab account with `kind: wiz` to turn this on. `/codereview:loop` then knows Wiz has finished a push from its `Wiz … Scanner` commit statuses, and reads each entry on the pushes that carry it:

- **Matched** once `Wiz SAST Scanner` counts no findings on a push Wiz has finished.
- **No effect** when Wiz reopens the finding's thread. The loop has the entry removed again and raises a WARNING naming the rule and file.
- **Not confirmed** when neither has happened by the latest push's 30-minute review deadline. With no other finding open, the loop waits for Wiz until then, and reports the entry with a WARNING that says how to settle it.

The scanner count as proof is untested: no run has yet shown whether Wiz leaves a finding its entry matched out of that count. The count also includes every other SAST finding on the MR, so while one remains, such as a real finding answered without a fix, the entry ends not confirmed.

Two limits:

- **SAST findings only.** For the other finding types, the ID a `.wiz` entry needs is not the one Wiz shows on the MR, so those findings are answered on their threads and the report says no entry was attempted.
- **GitLab only.** The `.wiz` file is the same on GitHub, but nothing here has been tested there, and GitHub has no bot list to say which account is Wiz's. On GitHub a Wiz finding is fixed in code or answered on its thread.

[`skills/fix/reference/wiz-false-positives.md`](skills/fix/reference/wiz-false-positives.md) has the details.

## Tests

`tests/snippets.sh` runs every shell snippet the skills tag `<!-- snippet-test: <name> -->` against recorded `gh`, `glab` and `git` output in `tests/fixtures/`, offline: the review-time and thread queries, the default-branch lookup, the bot lookup, the CodeRabbit and Wiz Code statuses, both hosts' freshness checks, including forks, missing MRs, auth failures and an unencrypted remote, and the `.wiz` edits, each run on a copy of a `.wiz` file kept with its case. It needs `bash` and `jq`.

## Why subagents share one checkout

A git worktree is cut from the repository's **default branch**, not from the branch you are reviewing. On a PR that is the worst possible base: files the branch added are missing entirely, and files it changed appear in their pre-change form — so a subagent in a worktree of its own either cannot find its file, or quietly reviews the finding against the one version of the code the finding is definitely not about. Both look like a confident answer.

So `/codereview:fix`'s subagents edit the ordinary checkout and commit nothing; the supervisor commits, one commit per finding. Findings that share a file are dispatched in separate waves so two subagents never write the same file at once.

For the same reason, `/codereview:fix` refuses to dispatch when the branch is **behind its base**. A stale branch makes a subagent judge a finding against superseded code and "correct" something that was already right. `/codereview:loop` clears that by merging the base in and re-running.

## Install

From the `ai-skills` marketplace:

```
/plugin marketplace add ChrisFmlyc/ai-skills
/plugin install codereview@ai-skills
```

Restart Claude Code so the new slash commands register.

## Update

```
/plugin marketplace update ai-skills
/plugin update codereview@ai-skills
```

## Uninstall

```
/plugin uninstall codereview@ai-skills
```
