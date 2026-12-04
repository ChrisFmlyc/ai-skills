# Wiz Code false positives

Wiz Code keeps counting a finding whose thread was answered and resolved. Its
commit status on the head stays `failed`, and on GitLab that makes the MR's
pipeline read `failed` when every CI job passed. Wiz stops counting a finding
once the repository's exceptions file, `.wiz` at the repo root, names it:

```yaml
ignore:
  sast:
    <rule ID>:
      # (ai-skills:fix) <the finding's title>: <why it is wrong about the code>
      /<path from the repo root>:
        reason: FALSE_POSITIVE
```

Wiz reads `.wiz` from the branch it scans, so an entry committed on the MR's
branch counts from the next push. An entry matches on rule ID and file path
and nothing else: it silences that rule for the whole file, and an entry with
the wrong rule ID does nothing and reports nothing.

Every entry this skill writes is one rule ID on one exact file path with
`reason: FALSE_POSITIVE`, under a comment giving the finding's title and the
subagent's reason. The supervisor writes all of them, through the `wiz-entry`
snippet below: they share one file, and subagents run in parallel.

A finding is Wiz Code's when the account that opened its thread is on the
GitLab bot list with kind `wiz`; the finding's text never makes it so. GitHub
has no bot list, so every finding there ends on Path A or Path B.

## Which answers get an entry

A `false-positive` answer comes from Path C, which has already answered and
resolved the thread. Take each one through these checks in order. At the
first that fails, stop: the finding ends as `commented`, and the report
carries what that row says.

| # | Check | When it fails, the report carries |
|---|---|---|
| 1 | The answer's `discussion_id` is 40 hex digits, `^[0-9a-f]{40}$`, and its packet has exactly one path on the `File(s):` line. That path is the entry's path. | a WARNING saying which of the two failed |
| 2 | Its `wiz_type` has a row in [Finding types](#finding-types). | `Finding #<n>: no .wiz entry attempted: the rule ID for a Wiz <wiz_type> finding can't be read from the MR.` For `unknown`, the same line ending `: Wiz's comment does not name the finding's type.` |
| 3 | The [`wiz-finding` query](#the-wiz-finding-query) prints a `rule_id`. | a WARNING quoting the query's `why` |
| 4 | No `Wiz entry without effect:` line names this category, rule ID and path ([An entry without effect](#an-entry-without-effect)). | `Finding #<n>: no .wiz entry attempted: an earlier entry for it had no effect.` |
| 5 | `.wiz` passes the path check in SKILL.md's *Before you start* step 1, run with `P='.wiz'`, and is not on the dirty list from that step. | a WARNING quoting what the check printed, or saying `.wiz` already had uncommitted changes |
| 6 | The [`wiz-entry` snippet](#the-wiz-entry-snippet), run with `add`, prints `added`, or prints `present` for an entry this run added. | for `refused: <why>`, a WARNING quoting it; for any other `present`, a WARNING that `.wiz` already ignores that rule on that file and Wiz reported the finding all the same |

After `added`, commit the entry as [Committing an entry](#committing-an-entry)
says. The finding ends as `false-positive`, reported with its category, rule
ID, file, reason and commit. After `present` for an entry this run added, the
finding ends as `false-positive` with that entry's commit: one entry covers
every finding of the rule in the file.

## Finding types

Wiz files an exception under the category of the scanner that raised the
finding, and the ID an entry needs differs by type. For a SAST finding it is
the ID on the `> Rule ID:` line of Wiz's comment. One row per type this skill
marks:

| `wiz_type` | `.wiz` category |
|---|---|
| `SAST` | `sast` |

Match `wiz_type` to the first column in any letter case, with or without a
word such as `finding` or `scanner` around it. IaC, secret, sensitive-data,
vulnerability and software-management findings have no row because the ID
their entry needs is not the one on the MR: Wiz documents the IaC ID as the
rule's `cspmRuleId`, and the secret and sensitive-data IDs as read from the
rule's URL in the Wiz portal.

## The `wiz-finding` query

It reads the rule ID from the note that opened the thread, with the answer's
`discussion_id` and the IDs of the Wiz Code accounts, comma-separated:

<!-- snippet-test: wiz-finding -->
```bash
set -o pipefail
glab api --hostname <host> "projects/<target_project_id>/merge_requests/<iid>/discussions/<discussion-id>" \
  | jq -c --argjson wiz '[<wiz-ids>]' '
      ([.notes[] | select(.system | not)][0]) as $n
      | ([($n.body // "") | split("\n")[] | gsub("[*`\r]"; "")
          | capture("^>\\s*Rule ID:\\s*(?<id>\\S+)\\s*$").id] | unique) as $ids
      | if ($n.author.id | IN($wiz[]) | not) then
          {rule_id: null, why: "a Wiz Code account did not open the thread"}
        elif ($ids | length) != 1 then
          {rule_id: null, why: "the comment gives \($ids | length) rule IDs on its Rule ID lines, not one"}
        elif ($ids[0] | test("^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$") | not) or ($ids[0] | ascii_downcase) == "all" then
          {rule_id: null, why: "the rule ID on the comment is not one plain identifier"}
        else {rule_id: $ids[0]} end'
```

It prints the rule ID under `rule_id` when a Wiz Code account wrote the first
note of the thread and that note gives exactly one rule ID, on a line reading
`> Rule ID: <id>` once Markdown emphasis and backticks are taken off.
Otherwise `rule_id` is `null` and `why` says what was wrong. The rule ID is
review text on its way into a file, so it is accepted only when it matches
`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` and is not `ALL` in any letter case:
`ALL` is Wiz's word for every rule.

## Committing an entry

```bash
ROOT=$(git rev-parse --show-toplevel) &&
git -C "$ROOT" --literal-pathspecs add -- .wiz &&
git -C "$ROOT" --literal-pathspecs commit --only -F - -- .wiz <<'MSG' &&
chore(wiz): mark <rule ID> on <path> as a false positive [F<number>]
MSG
git rev-parse HEAD
```

One commit per finding, holding `.wiz` and nothing else. It follows the rules
SKILL.md's *Collect the edits* gives a fix's commit: a failed `git add` or
`git commit` is a STOP with an ERROR, and the change stays uncommitted in
`.wiz` for a person. When the commit was to add an entry, the ERROR names the
entry and the finding's thread URL, and says that the thread is already
resolved: the person commits the entry, or takes it out of `.wiz` and reopens
the thread so the finding comes back to a run. A later run leaves the entry
to them: check 5 turns away a `.wiz` with uncommitted changes. Record the hash
against the finding, and write the entry down, with its category, rule ID,
path and commit, as one this run added.

## An entry without effect

`/codereview:loop` checks each entry once Wiz has scanned the push that
carries it. When Wiz reopened the finding's thread the entry matched nothing,
and the loop's next block names it under the `GitLab MR` line:

```
Wiz entry without effect: <category> <rule ID> on <path>
```

For each such line, before the first wave:

1. Run `.wiz` through check 5 in
   [Which answers get an entry](#which-answers-get-an-entry), then run the
   `wiz-entry` snippet with `remove`. A failed check 5 is a WARNING naming the
   entry, and nothing is removed.
2. On `removed`, commit `.wiz` as
   [Committing an entry](#committing-an-entry) does, with the message
   `chore(wiz): unmark <rule ID> on <path>, the entry had no effect`, and put
   the entry and that commit in the report. On `absent`, an earlier call from
   this loop has removed it already. On `refused: <why>`, raise a WARNING
   quoting it: the entry stays, and a person decides whether it goes.

The line holds for the whole run whatever `remove` printed: check 4 turns away
every answer for that category, rule ID and path. The finding's thread is
open again, so the finding is in the block like any other; its subagent
answers and resolves it, and it ends as `commented`.

## The `wiz-entry` snippet

It adds one entry to `.wiz`, or removes one this branch added. The snippet
closes this section. Fill in its last seven lines: the mode, `add` or
`remove`, then the entry's parts and the MR's base ref, each on one line
behind its label. `add` takes no `base` line, and `remove` no `note` line.

The parts go in through the quoted here-document, each behind its label, so
the shell reads none of them and no line of them can end the document. The
snippet then checks each part itself. The category is one of the five keys Wiz
reads. The rule ID passes the pattern in
[The `wiz-finding` query](#the-wiz-finding-query), which also covers a rule ID
that reaches a `remove` from `/codereview:loop`. The path is a plain path from
the repo root made of letters, digits and `. _ / + @ -`: one exact file, with
no glob character in it, that needs no quoting as a YAML key. The comment is
cut to printable ASCII on one line of at most 200 characters, so text from
the review cannot end the comment and start a key of its own. The base is
`refs/codereview/pr-<iid>-base`, the ref SKILL.md's *Before you start* step 4
fetched the MR's target branch into.

`remove` takes out only an entry this branch added. The entry has to be the
three lines `add` writes, and `git blame` has to give all three to one commit
above the base whose subject is
`chore(wiz): mark <rule ID> on <path> as a false positive [F<number>]`, as
[Committing an entry](#committing-an-entry) writes it. An entry from the base
branch fails that, and so does one a person wrote, changed or put back: blame
gives each line to the last commit that wrote it.

The snippet writes the new `.wiz` to a file beside it, named `.wiz.` and six
random characters, with the mode bits of `.wiz`, or of any new file when
there is no `.wiz` yet. It then renames that file over `.wiz` in one step, so
an interruption leaves the old `.wiz` or the new one, whole. Just before the
rename it checks that `.wiz` still holds what it read, or is still missing if
it read none, and refuses when it does not. That check spots a change made
while the snippet worked on its copy, but a write that lands between the
check and the rename, or the deletion of an emptied `.wiz`, is lost. Run one
call of the snippet at a time. The supervisor is the only writer of `.wiz` in
a run, so only a person or tool writing `.wiz` during the run can land a
write in that gap. A kill the shell cannot trap can leave the file beside
`.wiz` behind: it is untracked, and deleting it leaves `.wiz` as it is.

It prints one line:

| It prints | What happened |
|---|---|
| `added` | `.wiz` holds the entry. A missing `.wiz` is created. In an existing one the new lines go at the end of the deepest block already there, which is the rule's, the category's or the one under `ignore`, and every line that was there is kept as it was. |
| `present` | `.wiz` already holds that rule ID with that path, written with or without its leading `/`. Nothing changed. |
| `removed` | With `remove`: the entry's three lines are gone, and so is each key above them that they left empty. A `.wiz` with nothing left in it is deleted. |
| `absent` | With `remove`: `.wiz` holds no such entry. Nothing changed. |
| `refused: <why>` | Nothing changed. A part failed its check, `.wiz` is not a file the snippet edits, `.wiz` changed after the snippet read it, or with `remove` the entry is not one this branch added. The snippet edits plain block YAML: one `key:` to a line, indented with spaces. A tab, a carriage return, a byte-order mark, a flow mapping, a list, an anchor, alias, tag or merge key, uneven indentation, or a key repeated on the way to the entry gets a refusal that names the line. |

When a step of its own fails, such as reading or writing `.wiz` or running
`git blame`, it prints an `ERROR` to standard error in place of that line,
leaves `.wiz` as it was, and exits 1. STOP and raise that ERROR, naming the
entry.

<!-- snippet-test: wiz-entry -->
```bash
wiz_entry() (
  export LC_ALL=C
  ROOT=$(git rev-parse --show-toplevel) || exit 1
  W=$ROOT/.wiz
  IN=$(cat)
  field() { printf '%s\n' "$IN" | sed -n "s/^$1: //p" | head -n 1; }
  CATEGORY=$(field category) RULE=$(field rule) P=$(field path) BASE=$(field base)
  # the comment is printable ASCII on one line, so it cannot end the comment and start a key
  NOTE=$(field note | tr -cs ' -~' ' ' | cut -c1-200 | sed 's/^ *//; s/ *$//')
  refuse() { echo "refused: $1"; exit 0; }
  case $1 in add|remove) ;; *) echo 'ERROR: the mode is add or remove' >&2; exit 1 ;; esac
  case $CATEGORY in
    vulnerabilities|iac|sast|sensitive_data|software_management) ;;
    *) refuse 'the category is not one of the keys Wiz reads' ;;
  esac
  # one rule: a letter or digit, then letters, digits and . _ -, 128 at most, and never ALL
  case $RULE in ''|[!A-Za-z0-9]*|*[!A-Za-z0-9._-]*) refuse 'the rule ID is not one plain identifier' ;; esac
  [ "${#RULE}" -le 128 ] || refuse 'the rule ID is longer than 128 characters'
  LOWER=$(printf '%s' "$RULE" | tr '[:upper:]' '[:lower:]')
  [ "$LOWER" != all ] || refuse 'ALL is every rule, not one'
  # one exact file: a path from the repo root that holds no glob and needs no quoting as a YAML key
  case /$P/ in *//*|*/./*|*/../*) refuse 'the path is not a plain path from the repo root' ;; esac
  case $P in *[!A-Za-z0-9._/+@-]*) refuse 'the path has a character outside letters, digits and . _ / + @ -' ;; esac
  [ "$1" = remove ] || [ -n "$NOTE" ] || refuse 'there is no title and reason for the comment'
  # remove reads the commits above the base the freshness check fetched
  [ "$1" = add ] || printf '%s\n' "$BASE" | grep -Eqx 'refs/codereview/pr-[0-9]+-base' \
    || refuse 'the base is not the ref of the base the freshness check fetched'
  [ ! -L "$W" ] || refuse '.wiz is a symlink'
  [ ! -e "$W" ] || [ -f "$W" ] || refuse '.wiz is not a regular file'
  T=$(mktemp) || { echo 'ERROR: mktemp failed' >&2; exit 1; }
  trap 'rm -f -- "$T"' EXIT
  # the new .wiz is written to N, beside it, and renamed over it in one step
  N=$(mktemp "$ROOT/.wiz.XXXXXX") || { echo 'ERROR: mktemp failed' >&2; exit 1; }
  trap 'rm -f -- "$T" "$N"' EXIT
  SRC=/dev/null
  if [ -f "$W" ]; then
    # N starts as a copy of .wiz, mode bits and all; the edit reads the copy, and .wiz must still match it just before the rename
    cp -p "$W" "$N" || { echo 'ERROR: could not copy .wiz' >&2; exit 1; }
    SRC=$N
    BOM=$(head -c 3 "$N" | od -An -tx1 | tr -d ' \n')
    [ "$BOM" != efbbbf ] || refuse '.wiz starts with a byte-order mark'
  else
    # a new .wiz gets the mode bits the umask gives any new file
    chmod =rw "$N" || { echo 'ERROR: could not create .wiz' >&2; exit 1; }
  fi
  S=$(MODE=$1 CATEGORY=$CATEGORY RULE=$RULE P=$P NOTE=$NOTE OUT=$T awk '
    function stop(why) { printf "refused: line %d of .wiz %s\n", NR, why; bad = 1; exit }
    function pad(n,  s) { s = ""; while (length(s) < n) s = s " "; return s }
    BEGIN { cat = ENVIRON["CATEGORY"]; rule = ENVIRON["RULE"]; p = ENVIRON["P"]; q = sprintf("%c", 39) }
    {
      L[NR] = $0
      if (index($0, "\r")) stop("ends in a carriage return")
      if ($0 ~ /^[ \t]*$/ || $0 ~ /^[ \t]*#/) next
      match($0, /^[ \t]*/); ind = RLENGTH
      if (index(substr($0, 1, ind), "\t")) stop("is indented with a tab")
      rest = substr($0, ind + 1)
      if (rest ~ /^---[ ]*$/ && !keys && !docs) { docs = 1; next }
      # the key: quoted without escapes, or plain up to the colon that ends it
      c = substr(rest, 1, 1); kend = 0
      if (c == "\"") {
        if (match(rest, /^"[^"\\]*"/)) { key = substr(rest, 2, RLENGTH - 2); kend = RLENGTH + 1 }
      } else if (c == q) {
        i = index(substr(rest, 2), q)
        if (i) { key = substr(rest, 2, i - 1); kend = i + 2 }
      } else if (index("[]{},&*!|>%@`?", c) == 0 && rest !~ /^-( |$)/) {
        n = length(rest)
        for (i = 1; i <= n; i++)
          if (substr(rest, i, 1) == ":" && (i == n || substr(rest, i + 1, 1) == " ")) { kend = i; break }
        key = substr(rest, 1, kend - 1); sub(/ +$/, "", key)
        if (key ~ / #/ || key == "") kend = 0
      }
      if (!kend || substr(rest, kend) !~ /^:( |$)/) stop("is not a plain `key:` line")
      if (key == "<<") stop("is a merge key")
      val = substr(rest, kend + 1); sub(/^ +/, "", val); sub(/ +$/, "", val)
      if (val ~ /^#/) val = ""
      if (val ~ /^[&*!|>{[]/) stop("has an anchor, alias, tag, block or flow value")
      keys++
      # its parent is the nearest line above with a smaller indent
      while (depth > 0 && sind[depth] >= ind) depth--
      if (depth == 0) { if (ind > 0) stop("starts a top-level key off the left margin") }
      else {
        if (leaf[depth]) stop("is nested under a key that has a value")
        if (child[depth] == "") child[depth] = ind
        else if (child[depth] != ind) stop("is indented differently from the keys beside it")
      }
      depth++; sind[depth] = ind; leaf[depth] = (val != ""); child[depth] = ""
      if (depth == 2 && !unit) unit = ind
      # the entry sits at ignore > category > rule > path
      if (depth == 1) {
        in1 = (key == "ignore"); in2 = in3 = in4 = 0
        if (in1) { if (ig) stop("repeats the `ignore` key"); if (val != "") stop("gives `ignore` a value"); ig = NR }
      } else if (depth == 2) {
        in2 = (in1 && key == cat); in3 = in4 = 0
        if (in1) { igkids++; igchild = ind }
        if (in2) { if (ct) stop("repeats the category"); if (val != "") stop("gives the category a value"); ct = NR; ctind = ind }
      } else if (depth == 3) {
        in3 = (in2 && key == rule); in4 = 0
        if (in2) { ctkids++; ctchild = ind }
        if (in3) { if (rl) stop("repeats the rule ID"); if (val != "") stop("gives the rule a value"); rl = NR; rlind = ind }
      } else if (depth == 4) {
        k = key; sub(/^\//, "", k)
        in4 = (in3 && k == p)
        if (in3) { rlkids++; rlchild = ind }
        if (in4) { if (pt) stop("repeats the path"); pt = NR; ptind = ind; ptval = val }
      } else if (in4) ptkids++
      if (in1) igend = NR
      if (in2) ctend = NR
      if (in3) rlend = NR
      if (in4) ptend = NR
    }
    END {
      if (bad) exit
      out = ENVIRON["OUT"]; u = (unit ? unit : 2); n = 0
      if (ENVIRON["MODE"] == "add") {
        if (pt) { print "present"; exit }
        # the new lines go after the last key of the deepest block that is already there
        if (!ig) { at = NR; B[++n] = "ignore:"; B[++n] = pad(u) cat ":"; B[++n] = pad(2 * u) rule ":"; a = 3 * u }
        else if (!ct) { at = igend; a = (igchild == "" ? u : igchild); B[++n] = pad(a) cat ":"; B[++n] = pad(a + u) rule ":"; a += 2 * u }
        else if (!rl) { at = ctend; a = (ctchild == "" ? ctind + u : ctchild); B[++n] = pad(a) rule ":"; a += u }
        else { at = rlend; a = (rlchild == "" ? rlind + u : rlchild) }
        B[++n] = pad(a) "# (ai-skills:fix) " ENVIRON["NOTE"]
        B[++n] = pad(a) "/" p ":"
        B[++n] = pad(a + u) "reason: FALSE_POSITIVE"
        for (i = 1; i <= at; i++) print L[i] > out
        for (i = 1; i <= n; i++) print B[i] > out
        for (i = at + 1; i <= NR; i++) print L[i] > out
        print "added"; exit
      }
      if (!pt) { print "absent"; exit }
      # remove only the three lines add writes: the comment, the path and its one reason
      if (ptval != "" || ptkids != 1 || ptend != pt + 1 || L[pt] != pad(ptind) "/" p ":" \
          || L[pt + 1] !~ /^ +reason: FALSE_POSITIVE$/ || index(L[pt - 1], pad(ptind) "# (ai-skills:fix) ") != 1) {
        printf "refused: the entry for %s on /%s is not as this skill wrote it\n", rule, p; exit
      }
      D[pt - 1] = D[pt] = D[pt + 1] = 1
      # and each key above them that the removal leaves empty
      if (rlkids == 1) { D[rl] = 1; if (ctkids == 1) { D[ct] = 1; if (igkids == 1) D[ig] = 1 } }
      for (i = 1; i <= NR; i++) if (!D[i] && L[i] !~ /^[ \t]*$/) left = 1
      if (left) for (i = 1; i <= NR; i++) if (!D[i]) print L[i] > out
      printf "removed %d,%d\n", pt - 1, pt + 1
    }' "$SRC") || { echo 'ERROR: could not read .wiz' >&2; exit 1; }
  if [ "${S%% *}" = removed ]; then
    # they go only when one commit above the base wrote all three, under the subject that marks this entry.
    # --ignore-revs-file= clears any ignore list git config names: a skipped commit hands its lines to the one before it
    BLAME=$(git -C "$ROOT" blame --ignore-revs-file= --line-porcelain -L "${S#removed }" "^$BASE" -- .wiz) \
      || { echo 'ERROR: git blame could not read .wiz' >&2; exit 1; }
    S=$(printf '%s\n' "$BLAME" | RULE=$RULE P=$P awk '
      BEGIN { want = "summary chore(wiz): mark " ENVIRON["RULE"] " on " ENVIRON["P"] " as a false positive [F"; top = 1 }
      top { sha = $1; top = 0; next }
      index($0, want) == 1 && substr($0, length(want) + 1) ~ /^[0-9]+\]$/ { mark = 1 }
      $0 == "boundary" { base = 1 }
      /^\t/ { n++; if (n == 1) one = sha; if (mark && !base && sha == one) own++; mark = base = 0; top = 1 }
      END {
        if (n == 3 && own == 3) print "removed"
        else printf "refused: the entry for %s on /%s is not from a commit of this branch that marked it\n", ENVIRON["RULE"], ENVIRON["P"]
      }') || { echo 'ERROR: could not read the blame of .wiz' >&2; exit 1; }
  fi
  case $S in
    added|removed)
      # refuse when .wiz changed after it was read; a write between this check and the mv or rm is lost
      if [ "$SRC" = "$N" ]; then cmp -s "$N" "$W" 2>/dev/null; else [ ! -e "$W" ] && [ ! -L "$W" ]; fi \
        || refuse '.wiz changed after the snippet read it'
      if [ -s "$T" ]; then cat "$T" > "$N" && mv -f "$N" "$W"; else rm -f -- "$W"; fi \
        || { echo 'ERROR: could not write .wiz' >&2; exit 1; } ;;
  esac
  printf '%s\n' "$S"
)
wiz_entry '<mode>' <<'ENTRY'
category: <category>
rule: <rule-id>
path: <path>
note: <title>: <reason>
base: refs/codereview/pr-<iid>-base
ENTRY
```
