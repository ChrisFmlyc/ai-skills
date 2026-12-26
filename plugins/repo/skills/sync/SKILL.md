---
name: sync
description: Invoke after a Pull Request (PR) merges, or when a skill that owns a post-merge step hands off to it. With no arguments, /repo:sync switches to the default branch (main/master), fetches with prune, fast-forwards to origin, deletes the just-merged local feature branch, and reports "Ready." so the next branch starts fully in sync; it aborts on a dirty working tree or a detached HEAD rather than discarding anything. With --remove <branch> [<branch> ...], it removes the worktree and local branch of each named branch whose PR is merged, or that was never pushed and is empty, and says why it keeps any other. It never pushes and never deletes a remote branch.
metadata:
  version: "0.5.0"
---

# repo:sync — post-merge branch reset and worktree cleanup

The skill has two modes:

- **`/repo:sync`**: the user has just had a PR squash-merged into the default branch on GitHub, or a merge request (MR) on GitLab, and the remote feature branch was deleted. This mode brings the local checkout into the same state and leaves a clear-context handoff for the next prompt. Follow § The flow.
- **`/repo:sync --remove <branch> [<branch> ...]`**: the named branches are finished with. This mode removes their worktrees and local branches. Follow § Remove named branches.

## Who may invoke this

Either the user typing `/repo:sync`, or a skill that owns a post-merge step and delegates to it rather than hand-rolling the equivalent git commands. Delegation is the point: the whole reason this skill exists is so post-merge cleanup has exactly one implementation.

A skill that owns the post-merge step calls either mode without asking the user again. For `--remove`, it names the branches its own work used.

It is safe to delegate to because it refuses to discard a change git reports or a commit that is nowhere else. Files git ignores are outside that: `--remove` deletes them with the worktree (§ Remove named branches), so a caller whose worktrees hold an ignored file worth keeping copies it out first.

- **With no arguments**, the skill aborts on a dirty working tree and on a detached HEAD, and it warns instead of deleting when a feature branch holds more local commits than a squash-merge would explain. Those refusals belong to the user; a caller must surface them verbatim and stop, never auto-stash, auto-discard, or retry around them.
- **With `--remove`**, a branch that fails a check is kept. That is a normal result: the caller passes the list on, reasons included, and carries on with its own work.

## Non-goals (do not do these)

- No push, force-push, amend, or rebase, and no deleting a remote branch.
- No history rewrites on the default branch.
- No `git reset --hard`, no `git clean -fd`, no `git worktree remove --force`, no destructive working-tree commands.
- No sweep of the repo's branches or worktrees. Each mode touches only the branch it is on or the branches it is given.

## The flow

With no arguments, run these in order. If any step fails, stop and surface the error verbatim. Do not paper over.

### 1. Detect the default branch

```bash
git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's|^origin/||'
```

If empty, fall back to:

```bash
git remote show origin 2>/dev/null | awk '/HEAD branch/ {print $NF}'
```

Save as `DEFAULT_BRANCH`. If both fail (no `origin`, or no HEAD ref), abort:

> Could not determine the default branch. Tell me whether this repo uses `main` or `master` and I'll continue.

### 2. Check current branch + working tree

```bash
git rev-parse --abbrev-ref HEAD          # current branch (or "HEAD" if detached)
git status --porcelain                    # non-empty = uncommitted changes
```

If on detached HEAD, abort:

> Detached HEAD — not on a branch. Check out a branch first, then re-run `/repo:sync`.

If `git status --porcelain` returns ANY lines, abort:

> Working tree isn't clean — uncommitted changes on `<branch>`. Commit, stash, or discard them first, then re-run `/repo:sync`.

The user owns this decision. Do not auto-stash, do not auto-discard.

### 3. If already on the default branch

```bash
git fetch origin --prune
git pull --ff-only
```

### 4. Otherwise (on a feature branch)

Save the feature branch name as `FEATURE_BRANCH`.

```bash
git fetch origin --prune
```

The `--prune` is load-bearing: after a squash-merge and the host deleting the branch (GitHub, or GitLab when the MR was set to delete it), this removes the stale remote-tracking ref. The branch's upstream then shows as `[gone]`, which is the signal that the PR was merged.

Detect upstream state:

```bash
git for-each-ref --format='%(upstream:track)' "refs/heads/$FEATURE_BRANCH"
```

- `[gone]` → continue to 4a (the expected post-merge case).
- empty or `[ahead/behind ...]` → upstream still exists; continue to 4b.
- no upstream configured at all → continue to 4c.

### 4a. Upstream is `[gone]` (PR was squash-merged + branch deleted)

```bash
git checkout "$DEFAULT_BRANCH"
git pull --ff-only
```

Before deleting the now-orphaned local branch, check for commits that exist on it but not on the default branch:

```bash
git log "$FEATURE_BRANCH" --not "$DEFAULT_BRANCH" --oneline
```

After a squash-merge this normally shows the original (un-squashed) feature-branch commits — that's expected because the squashed commit on `main` has different hashes. If the list looks roughly like what was in the PR, proceed:

```bash
git branch -D "$FEATURE_BRANCH"
```

`-D` (force) is required because `-d` refuses to delete branches whose commits don't trace into the default branch, and after squash-merge they don't.

If the count is conspicuously larger than the PR contained (you have local-only WIP that never got pushed), STOP and warn:

> `<FEATURE_BRANCH>` has N local commits not on `<DEFAULT_BRANCH>` — that's more than I'd expect from a squash-merge. Confirm there's no unmerged work here before I delete: `git log '<FEATURE_BRANCH>' --not '<DEFAULT_BRANCH>'`. Re-run `/repo:sync` once you've checked, or delete manually with `git branch -D -- '<FEATURE_BRANCH>'`.

### 4b. Upstream still exists

The PR likely isn't merged yet. On GitLab a merged MR can land here too: its source branch stays on origin unless the MR was set to delete it. Either way, don't delete the local branch. Still bring the default branch up to date:

```bash
git checkout "$DEFAULT_BRANCH"
git pull --ff-only
git checkout "$FEATURE_BRANCH"   # leave the user where they were
```

### 4c. No upstream configured

The branch was created locally and never pushed. Treat like 4b — don't delete (might be WIP), but offer the explicit-delete command. Switch to default, pull, switch back.

### 5. Report

End with one tight summary the assistant uses as context for the next prompt. In every command printed for the user to copy, here and in 4a's warning, each branch name goes inside single quotes, with each `'` in the name written as `'\''`, so a name holding `$(…)` or backticks reaches git as plain text. Pick the variant that matches what actually happened:

**Standard post-merge reset (4a):**

> On `<DEFAULT_BRANCH>`, synced to origin (now at `<short-sha>`).
> Cleaned up: `<FEATURE_BRANCH>`.
> Ready.

**Already on default (3):**

> On `<DEFAULT_BRANCH>`, synced to origin (now at `<short-sha>`). No feature branch to clean up. Ready.

**Skipped deletion (4b/4c):**

> Synced `<DEFAULT_BRANCH>` to origin (now at `<short-sha>`). On `<FEATURE_BRANCH>`, kept checked out (upstream still exists / no upstream — not safe to delete automatically). If you want to abandon this branch anyway, switch to `<DEFAULT_BRANCH>` and delete it manually: `git switch -- '<DEFAULT_BRANCH>' && git branch -D -- '<FEATURE_BRANCH>'`. Ready.

The single word "Ready." at the end is the handoff signal: the next user prompt is fresh work, not a continuation of the merged feature.

The user's next prompt describes the next piece of work. Branch creation is **not** part of `/repo:sync` — it ends at `Ready.` Defer to `/repo:newbranch`, which creates the branch and worktree for new work.

## Remove named branches

`/repo:newbranch` gives each piece of work its own worktree, and `--remove` clears it away afterwards. Run the script that ships with this skill once, with every branch in the one call:

```bash
bash '<skill-dir>/scripts/remove-worktrees.sh' --session-dir '<session-dir>' -- '<branch>' ['<branch>' …]
```

- `<skill-dir>` is the folder this `SKILL.md` is in.
- `<session-dir>` is the absolute path of the folder this session was started in, as your environment gave it at the start. The shell may have moved since, so `pwd` is not the answer. If you cannot tell, ask.
- Quote each value as step 5 of the flow says.

The script works from the main checkout whichever folder you call it from. It leaves that checkout's branch, files and index alone, so the checkout can be dirty or in use by another session.

It removes a branch and its worktree only when all of these hold:

- **The work is finished**, in one of two ways:
  - The host confirms, through `gh` or `glab`, that a PR from the branch is merged and none is open, and every local commit is in the merged PR's head commit. The comparison is with that commit because a squash-merge puts none of the branch's own commits on the default branch. A branch missing from the host proves nothing, and one still there blocks nothing. Only PRs in the repository `origin` names count, so in a clone of a fork, a branch merged by a PR into the upstream repository is kept.
  - The branch was never pushed and has no commits of its own: the host has no PR from it, it is not on origin, and origin's default branch already holds every commit on it.
- **The worktree holds nothing unsaved**: no uncommitted or untracked file, and no file git is told to ignore edits to.
- **The folder is free**: it is not locked, is not the main checkout, and does not hold the folder this session was started in, the folder the script was called from, or another worktree.
- **The branch is not the default branch**, as origin names it.

**Ignored files are deleted with the worktree.** Git does not count an ignored file, such as a local `.env`, as a change, so it blocks nothing and goes when the folder goes.

The script prints one line per branch and carries on after one it keeps:

| Line starts with | Meaning |
|---|---|
| `removed` | the branch is deleted, and its worktree if it had one; the line gives the commit it was on, so `git branch -- '<branch>' <commit>` brings the branch back |
| `gone` | there is no local branch or worktree with that name, which is fine |
| `kept` | a check failed or git refused, and nothing was removed |
| `partly` | the worktree is gone or has lost files, and the branch stayed |

An `ERROR:` line and exit status 2 mean it stopped before touching anything: pass the message on.

The script is the only thing that removes here. When it keeps a branch, leave the branch and worktree as they are and give the reason. Unlocking, stashing, committing or deleting something to get past a check is the user's decision.

Finish with a short list, leaving out any line with nothing in it:

> Removed: `<branch>` (was `<short-sha>`), `<branch>` (was `<short-sha>`).
> Already gone: `<branch>`.
> Kept: `<branch>`, because `<reason>`.

## Why these guardrails matter

- **Refuse-on-dirty**: silent stashing can lose the user's uncommitted work. Make them choose.
- **`[gone]` detection, not blind deletion**: a branch with an alive upstream may be mid-review on a different machine, or an unmerged WIP. Deleting locally without that signal can lose work.
- **`-D` after squash-merge is intentional**: `git branch -d` will refuse because squash-merge produces a different commit hash. That refusal is a feature, not a bug — but in the squash-merge case we know the work is preserved (in the squashed commit), so `-D` is the right tool.
- **No unprompted runs**: a run starts with the user, who resets context between PRs deliberately, or with a skill whose post-merge step the user set going. An agent reaching for either mode on its own ("I see you've merged, let me clean up") may run before the user has reviewed remaining local state. See § Who may invoke this for the boundary.
