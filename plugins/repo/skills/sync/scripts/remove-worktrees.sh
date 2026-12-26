#!/usr/bin/env bash
# Removes the worktree and the local branch of each named branch whose PR (or
# GitLab MR) is merged, or that was never pushed and has no commits of its own.
# A branch that fails a check keeps both, and the run carries on with the next
# one.
#
#   remove-worktrees.sh --session-dir <dir> [--] <branch> [<branch> ...]
#
# <dir> is the absolute path of the folder the agent's session was started in.
#
# Prints one line per branch, starting with:
#   removed  the branch is deleted, and its worktree if it had one
#   gone     there is no local branch or worktree with that name
#   kept     a check failed, or git refused; nothing was removed
#   partly   the worktree was removed or damaged, and the branch is still there
# Exits 0 once every branch has its line, and 2 when it could not start.
#
# Needs git 2.36, and gh for GitHub or glab and jq for GitLab. Runs on bash 3.2,
# which macOS ships.
set -u
export GIT_TERMINAL_PROMPT=0
# git sets some of these for its hooks. Inherited, they would aim the commands below
# at another repository, or have one index stand in for that of every worktree.
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_NAMESPACE

die() { printf 'ERROR: %s\n' "$1" >&2; exit 2; }

session_dir=
while [ $# -gt 0 ]; do
  case $1 in
    --session-dir) [ $# -ge 2 ] || die '--session-dir needs a folder'; session_dir=$2; shift 2 ;;
    --) shift; break ;;
    -*) die "unknown option: $1" ;;
    *) break ;;
  esac
done
case $session_dir in
  /*) ;;
  *) die '--session-dir needs the absolute path of the folder this session was started in' ;;
esac
[ $# -gt 0 ] || die 'name at least one branch'

start_dir=$(pwd -P)
session_dir=$(cd "$session_dir" 2>/dev/null && pwd -P || printf '%s' "$session_dir")
errors=$(mktemp) || die 'mktemp failed'
trap 'rm -f -- "$errors"' EXIT

# Prints a branch's report on one line, whatever git, the host or a path put in it.
say() { printf '%s' "$1" | tr -s '[:cntrl:]' ' '; echo; }

# Is folder $1 the folder $2, or inside it? -ef sees through letter case and symlinks.
inside() {
  local d=$1
  case $1/ in "$2"/*) return 0 ;; esac
  while [ -n "$d" ]; do
    [ "$d" -ef "$2" ] && return 0
    d=${d%/*}
  done
  return 1
}

# Reads git's worktree list into `main`, the main checkout, and `all`, every
# path. For the branch $1 it sets `found`, how many worktrees have it checked
# out, `wt`, the path of one, and `locked`.
read_worktrees() {
  local field path='' mine=''
  main='' wt='' locked='' found=0 all=()
  while IFS= read -r -d '' field; do
    case $field in
      'worktree '*)
        path=${field#worktree }
        mine=''
        all[${#all[@]}]=$path
        [ -n "$main" ] || main=$path ;;
      "branch refs/heads/$1") wt=$path; mine=yes; found=$((found + 1)) ;;
      locked|'locked '*) [ -z "$mine" ] || locked=yes ;;
    esac
  done < <(git worktree list --porcelain -z 2>/dev/null)
}

# The commit the local branch $1 is on, empty when there is no such branch.
# for-each-ref prints names as stored, so a name that differs only in letter
# case is another branch even where the file system ignores case.
tip_of() {
  git for-each-ref --format='%(refname) %(objectname)' "refs/heads/$1" |
    while read -r name oid; do [ "$name" != "refs/heads/$1" ] || printf '%s' "$oid"; done
}

# Lists the PRs from branch $1 in the repository origin names into `rows`, one
# `<state> <head commit> <number>` per line, and sets `kind`. On failure sets `why`.
list_prs() {
  local url host real path='' query
  rows=''
  url=$(git remote get-url origin 2>/dev/null) || { why='there is no origin remote, so no host can confirm the merge'; return 1; }
  case $url in
    *://*) path=${url#*://}; host=${path%%/*}; path=${path#*/}; host=${host##*@}; host=${host%%:*} ;;
    *:*) host=${url%%:*}; host=${host##*@}; path=${url#*:} ;;
    *) host='' ;;
  esac
  path=${path#/}; path=${path%/}; path=${path%.git}
  case $url in
    http://*|https://*) ;;
    *) # an SSH host can be an alias from ~/.ssh/config; ssh -G prints its real name without connecting
      real=$(ssh -G -- "$host" </dev/null 2>/dev/null | sed -n 's/^hostname //p')
      host=${real:-$host} ;;
  esac
  host=$(printf '%s' "$host" | tr '[:upper:]' '[:lower:]')
  # the names both hosts give their SSH server on port 443
  case $host in ssh.github.com|altssh.gitlab.com) host=${host#*ssh.} ;; esac
  # Both lookups name the host and the repository. Left to choose, gh follows GH_REPO,
  # and both tools prefer a remote called upstream to origin.
  case $host in
    *github*)
      kind=github
      # gh fetches page after page up to the limit, so this one means every PR: an
      # open one that was cut off would let a merged one approve the removal
      rows=$(gh pr list --repo "$host/$path" --head "$1" --state all --limit 1000000 --json state,headRefOid,number,headRefName \
        --jq '.[] | [.state, .headRefOid, .number, .headRefName] | @tsv' </dev/null 2>"$errors") ;;
    *gitlab*)
      kind=gitlab
      rows=$(set -o pipefail
        query=$(jq -rn --arg p "$path" --arg b "$1" \
          '@uri "projects/\($p)/merge_requests?state=all&source_branch=\($b)&per_page=100"' 2>"$errors") || exit 1
        glab api --paginate --hostname "$host" "$query" </dev/null 2>"$errors" |
          jq -rs '(if length == 0 then error("no response from glab") else add end)[] | [.state, .sha, .iid, .source_branch] | @tsv' 2>>"$errors") ;;
    *) why="origin is not on a GitHub or GitLab host, so nothing can confirm the merge"; return 1 ;;
  esac || { why=$(head -n 3 "$errors"); why="could not look up its PR: $why"; return 1; }
  # keep only this branch's rows
  rows=$(printf '%s\n' "$rows" | while read -r state oid number name; do
    [ "$name" != "$1" ] || printf '%s %s %s\n' "$state" "$oid" "$number"
  done)
}

# The branch the HEAD of origin is on, read from `git ls-remote --symref` output.
# Empty when origin names none.
origin_head() { sed -nE 's#^ref: refs/heads/([^[:space:]]+)[[:space:]]+HEAD$#\1#p'; }

# Fetches commit $1, which the ref $2 of origin holds, unless it is here already.
# Moves no ref. Reports no failure: using the commit then fails.
fetch_commit() {
  git cat-file -e "$1^{commit}" 2>/dev/null ||
    git fetch --quiet --no-tags --no-write-fetch-head --no-recurse-submodules --refmap= origin "$2" </dev/null >/dev/null 2>&1
}

# Was branch $1, on commit $2, never pushed, with every commit already on
# origin's default branch? Sets `proof` or `why`.
unused() {
  local refs oid own
  refs=$(git ls-remote --symref origin HEAD "refs/heads/$1" </dev/null 2>/dev/null) ||
    { why='it has no PR, and origin did not answer whether it was pushed'; return 1; }
  if printf '%s\n' "$refs" | cut -f 2 | grep -qxF "refs/heads/$1"; then why='it is on origin, but has no PR'; return 1; fi
  # the commit origin has now: the local origin/<default> can still hold commits
  # that a force-push dropped from origin
  oid=$(printf '%s\n' "$refs" | sed -nE 's#^([0-9a-f]+)[[:space:]]+HEAD$#\1#p')
  fetch_commit "$oid" HEAD
  own=$(git rev-list --count "$2" --not "$oid" 2>/dev/null) ||
    { why="it has no PR, and could not fetch origin's default branch to compare with"; return 1; }
  [ "$own" = 0 ] || { why="it has no PR, and $own commit(s) that are not on origin's default branch"; return 1; }
  proof='never pushed, with no commits of its own'
}

# Is everything on branch $1, at commit $2, safely elsewhere? Sets `proof` to
# where, or `why` to the reason it is not.
finished() {
  local state oid number label ref extra
  proof='' why='' kind=''
  list_prs "$1" || return 1
  [ -n "$rows" ] || { unused "$1" "$2"; return; }
  why='the host has no merged PR from this branch'
  while read -r state oid number; do
    case $kind in github) label="PR #$number" ;; *) label="MR !$number" ;; esac
    case $state in
      OPEN|opened|locked) why="$label is still open"; return 1 ;;
      CLOSED|closed) why="$label was closed without merging" ;;
    esac
  done <<< "$rows"
  while read -r state oid number; do
    case $state in MERGED|merged) ;; *) continue ;; esac
    case $kind in
      github) label="PR #$number" ref="refs/pull/$number/head" ;;
      *) label="MR !$number" ref="refs/merge-requests/$number/head" ;;
    esac
    case $oid in ''|*[!0-9a-f]*) why="the host gave no head commit for $label"; continue ;; esac
    # the PR may hold a push made elsewhere
    fetch_commit "$oid" "$ref"
    extra=$(git rev-list --count "$oid..$2" 2>/dev/null) ||
      { why="could not fetch the head commit of $label to compare with"; continue; }
    [ "$extra" != 0 ] || { proof="merged in $label"; return 0; }
    why="$extra local commit(s) are not in $label, which is merged"
  done <<< "$rows"
  return 1
}

# Why the worktree $wt has to stay, printed; nothing when it can go.
worktree_blocker() {
  local other top changes count hidden
  [ "$found" = 1 ] || { echo "it is checked out in $found worktrees"; return; }
  [ "$wt" != "$main" ] || { echo "it is checked out in the main checkout, $main"; return; }
  [ -z "$locked" ] || { echo "its worktree is locked: $wt"; return; }
  ! inside "$session_dir" "$wt" || { echo "this session was started in its worktree, $wt"; return; }
  ! inside "$start_dir" "$wt" || { echo "this command is running from its worktree, $wt"; return; }
  for other in "${all[@]}"; do
    [ "$other" = "$wt" ] || ! inside "$other" "$wt" || { echo "another worktree is inside its worktree: $other"; return; }
  done
  [ -e "$wt" ] || return
  # a worktree without its .git file would answer for whatever repository is around it
  top=$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)
  [ "$top" -ef "$wt" ] || { echo "git cannot read its worktree, $wt"; return; }
  # both flags matter: a repository can be set to hide untracked files, or changes
  # in its submodules
  changes=$(git -C "$wt" status --porcelain --untracked-files=all --ignore-submodules=none 2>/dev/null) ||
    { echo "git status failed in its worktree, $wt"; return; }
  count=$(printf '%s' "$changes" | grep -c '')
  [ "$count" = 0 ] || { echo "$count uncommitted or untracked file(s) in $wt"; return; }
  # git status skips a file marked assume-unchanged or skip-worktree, edited or not.
  # A name git prints in quotes counts as there. Bash 3.2 cannot parse `case` in $().
  hidden=$(git -C "$wt" ls-files -v | grep '^[a-zS] ' | cut -c3- | while IFS= read -r f; do
    [ "${f#\"}" != "$f" ] || [ -e "$wt/$f" ] || [ -L "$wt/$f" ] || continue
    printf '%s' "$f"
    break
  done)
  [ -z "$hidden" ] || echo "git is told to ignore edits to $hidden in $wt"
}

# How many files and folders the worktree folder $1 holds, 0 when it is missing.
size_of() { find "$1/" 2>/dev/null | wc -l; }

remove() {
  local b=$1 checked tip blocker message size what=branch
  checked=$(git check-ref-format --branch "$b" 2>/dev/null)
  [ "$checked" = "$b" ] || { say "kept $b: not a valid branch name"; return; }
  read_worktrees "$b"
  tip=$(tip_of "$b")
  if [ -z "$tip" ]; then
    if [ "$found" = 0 ]; then say "gone $b: no local branch or worktree with this name"
    else say "kept $b: the branch is gone, but a worktree is still set to it: $wt"; fi
    return
  fi
  case $b in main|master|"$default") say "kept $b: it is a default branch"; return ;; esac
  if [ "$found" != 0 ]; then
    blocker=$(worktree_blocker)
    [ -z "$blocker" ] || { say "kept $b: $blocker"; return; }
  fi
  finished "$b" "$tip" || { say "kept $b: $why"; return; }
  [ -n "$default" ] || { say "kept $b: it could be the default branch: origin did not say which one that is"; return; }

  if [ "$found" != 0 ]; then
    if [ -e "$wt" ]; then what="branch and worktree $wt"; else what="branch, and the record of its missing worktree $wt"; fi
    size=$(size_of "$wt")
    # git checks for changes again as it removes. The override makes that check see a
    # file written since ours, even in a repository set to hide untracked files.
    message=$(git -c status.showUntrackedFiles=all worktree remove -- "$wt" 2>&1) || {
      read_worktrees "$b"
      # git deletes the folder before its record, so a worktree that is still
      # listed can have lost files
      if [ "$found" != 0 ] && [ "$(size_of "$wt")" -ge "$size" ]; then say "kept $b: git refused to remove its worktree: $message"
      else say "partly $b: git could not delete all of its worktree, and the branch is kept: $message"; fi
      return
    }
  fi
  # git branch -D deletes a branch wherever it points by then. update-ref deletes it
  # only while it is still on the commit the checks passed, in one step, but does not
  # mind that a worktree uses it. So a dry-run fetch into the branch goes first: git
  # refuses that, as branch -D does, for a branch checked out, rebased or bisected.
  if ! message=$(git fetch --quiet --dry-run --no-tags --no-write-fetch-head --no-recurse-submodules \
      --no-auto-maintenance . "refs/heads/$b:refs/heads/$b" </dev/null 2>&1); then
    message="it may still be in use: $message"
  elif message=$(git update-ref --no-deref -d "refs/heads/$b" "$tip" 2>&1); then
    # branch -D drops the settings of the branch too; this fails when it has none
    git config --local --remove-section "branch.$b" >/dev/null 2>&1
    say "removed $b: $what (was $tip, $proof)"
    return
  else message="git refused to delete it: $message"; fi
  [ "$(tip_of "$b")" = "$tip" ] || message='it moved to another commit during this run'
  if [ "$found" = 0 ]; then say "kept $b: $message"; else say "partly $b: worktree removed, branch kept: $message"; fi
}

read_worktrees ''
[ -n "$main" ] || die 'could not list the worktrees: run this inside a git repository, with git 2.36 or later'
cd "$main" || die "cannot enter the main checkout, $main"
# Ask origin itself: the local origin/HEAD can be missing, and still names the old
# default branch after a rename. When this is empty, no branch is removed.
default=$(git ls-remote --symref origin HEAD </dev/null 2>/dev/null | origin_head)

for branch in "$@"; do remove "$branch"; done
