"""Tests for /repo:sync --remove. Run: python3 -m unittest discover -s plugins/repo/tests

Each test gets a throwaway clone, its origin, and stand-ins for ssh, gh and
glab, so nothing leaves the machine. Needs git 2.36 and jq. BASH_UNDER_TEST
picks the bash that runs the script.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', 'skills', 'sync', 'scripts', 'remove-worktrees.sh')
BASH = os.environ.get('BASH_UNDER_TEST', 'bash')

# Runs the git command ssh was asked for on this machine, and logs it. For ssh -G,
# <host>-work is an alias of <host>.
SSH = '''#!/bin/sh
for last; do :; done
[ "$1" != -G ] || { printf 'user git\\nhostname %s\\nport 22\\n' "${last%-work}"; exit; }
echo "$last" >> "$FAKE_ROOT/ssh.log"
cd "$FAKE_ROOT/hosted" && eval "$last"
'''
# Answers from prs.json as gh does: for the repository in --repo or else GH_REPO,
# filtered by --head, newest first, cut to --limit, then through --jq.
GH = '''#!/usr/bin/env python3
import json, os, subprocess, sys
root, args = os.environ['FAKE_ROOT'], sys.argv[1:]
if os.path.exists(root + '/host-down'):
    sys.exit('error connecting to api.github.com')
assert args[:2] == ['pr', 'list'] and args[args.index('--state') + 1] == 'all', args
repo = args[args.index('--repo') + 1] if '--repo' in args else os.environ['GH_REPO']
prs = [p for p in json.load(open(root + '/prs.json'))
       if (p['repo'], p['headRefName']) == (repo, args[args.index('--head') + 1])]
prs = sorted(prs, key=lambda p: -p['number'])[:int(args[args.index('--limit') + 1]) if '--limit' in args else 30]
sys.exit(subprocess.run(['jq', '-r', args[args.index('--jq') + 1]], input=json.dumps(prs), text=True).returncode)
'''
# Answers as glab api --paginate does: one JSON array per page.
GLAB = '''#!/usr/bin/env python3
import json, os, sys
from urllib.parse import parse_qs, unquote, urlsplit
root, args = os.environ['FAKE_ROOT'], sys.argv[1:]
if os.path.exists(root + '/host-down'):
    sys.exit('401 Unauthorized')
url = urlsplit(args[-1])
query = parse_qs(url.query, strict_parsing=True)
projects, project, requests = url.path.split('/')
assert args[:3] == ['api', '--paginate', '--hostname'] and (projects, requests) == ('projects', 'merge_requests'), args
assert query['state'] == ['all'], args
wanted = [args[3] + '/' + unquote(project)] + query['source_branch']
states = {'OPEN': 'opened', 'CLOSED': 'closed', 'MERGED': 'merged'}
for p in json.load(open(root + '/prs.json')) + [None]:
    print(json.dumps([{'state': states[p['state']], 'sha': p['headRefOid'], 'iid': p['number'],
                       'source_branch': p['headRefName']}]
                     if p and [p['repo'], p['headRefName']] == wanted else []))
'''


class Case(unittest.TestCase):
    host = 'github.com'
    pull = 'refs/pull/%d/head'

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        bin_dir = os.path.join(self.root, 'bin')
        os.makedirs(bin_dir)
        for name, text in (('ssh', SSH), ('gh', GH), ('glab', GLAB)):
            with open(os.path.join(bin_dir, name), 'w') as f:
                f.write(text)
            os.chmod(f.name, 0o755)
        # Inherited, GIT_DIR and its like would aim these commands at the repository of the caller
        inherited = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env = dict(inherited, FAKE_ROOT=self.root, PATH=bin_dir + os.pathsep + os.environ['PATH'],
                        GIT_SSH_COMMAND=os.path.join(bin_dir, 'ssh'), GIT_SSH_VARIANT='simple',
                        GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com',
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')
        self.origin = 'git@%s:example/repo.git' % self.host
        self.prs = []
        self.save_prs()
        self.hosted = os.path.join(self.root, 'hosted', 'example', 'repo.git')
        os.makedirs(self.hosted)
        self.git(self.hosted, 'init', '-q', '--bare', '-b', 'main')
        self.main = os.path.join(self.root, 'repo')
        os.makedirs(self.main)
        self.git(self.main, 'init', '-q', '-b', 'main')
        self.write(self.main, '.gitignore', '.env\nnested/\n')
        self.git(self.main, 'add', '.')
        self.git(self.main, 'commit', '-q', '-m', 'first')
        self.git(self.main, 'remote', 'add', 'origin', self.origin)
        self.git(self.main, 'push', '-q', '-u', 'origin', 'main')
        self.git(self.main, 'remote', 'set-head', 'origin', 'main')

    def git(self, cwd, *args, ok=True):
        r = subprocess.run(['git', '-C', cwd] + list(args), env=self.env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if ok and r.returncode:
            self.fail('git %s: %s' % (' '.join(args), r.stderr))
        return r.stdout.strip()

    def write(self, folder, name, text='x\n'):
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a') as f:
            f.write(text)

    def save_prs(self):
        with open(os.path.join(self.root, 'prs.json'), 'w') as f:
            json.dump(self.prs, f)

    def commit(self, wt, name):
        self.write(wt, name)
        self.git(wt, 'add', name)
        self.git(wt, 'commit', '-q', '-m', name)
        return self.git(wt, 'rev-parse', 'HEAD')

    def path(self, branch):
        return os.path.join(self.root, 'repo-worktrees', branch.replace('/', '-'))

    def worktree(self, branch, commits=2, push=True):
        """A branch in its own worktree, pushed unless told otherwise."""
        wt = self.path(branch)
        self.git(self.main, 'worktree', 'add', '-q', '--no-track', '-b', branch, wt, 'origin/main')
        for i in range(commits):
            self.commit(wt, '%s-%d' % (branch.replace('/', '-'), i))
        if push:
            self.git(wt, 'push', '-q', 'origin', 'refs/heads/' + branch)
        return wt

    def pr(self, branch, state='MERGED', head=None):
        """A PR from the branch, squash-merged on the host when MERGED."""
        number = len(self.prs) + 1
        head = head or self.git(self.main, 'rev-parse', 'refs/heads/' + branch)
        self.git(self.hosted, 'update-ref', self.pull % number, head)
        if state == 'MERGED':
            tree = self.git(self.hosted, 'rev-parse', head + '^{tree}')
            squash = self.git(self.hosted, 'commit-tree', tree, '-p', 'main', '-m', 'squash')
            self.git(self.hosted, 'update-ref', 'refs/heads/main', squash)
        self.prs.append({'number': number, 'state': state, 'headRefOid': head, 'headRefName': branch,
                         'repo': self.host + '/example/repo'})
        self.save_prs()

    def merged(self, branch):
        wt = self.worktree(branch)
        self.pr(branch)
        return wt

    def run_script(self, *branches, session=None, cwd=None, code=0):
        r = subprocess.run([BASH, SCRIPT, '--session-dir', session or self.main, '--'] + list(branches),
                           cwd=cwd or self.main, env=self.env, text=True, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((r.returncode, r.stderr), (code, ''))
        return r.stdout.splitlines()

    def has_branch(self, branch):
        return bool(self.git(self.main, 'for-each-ref', 'refs/heads/' + branch))

    def assert_removed(self, branch, line, proof):
        self.assertTrue(line.startswith('removed %s: ' % branch), line)
        self.assertIn(proof, line)
        self.assertFalse(self.has_branch(branch), line)
        self.assertFalse(os.path.exists(self.path(branch)), line)
        self.assertNotIn(self.path(branch), self.git(self.main, 'worktree', 'list', '--porcelain'))

    def assert_kept(self, branch, line, reason, folder=True):
        self.assertTrue(line.startswith('kept %s: ' % branch), line)
        self.assertIn(reason, line)
        self.assertTrue(self.has_branch(branch), line)
        self.assertEqual(os.path.exists(self.path(branch)), folder, line)


class Merged(Case):
    ssh_host = 'ssh.github.com'

    def test_merged_and_clean_while_the_branch_is_still_on_the_host(self):
        wt = self.merged('feat/a')
        self.write(wt, '.env', 'SECRET=1\n')  # ignored, so it goes with the worktree
        tip = self.git(wt, 'rev-parse', 'HEAD')
        [line] = self.run_script('feat/a')
        self.assert_removed('feat/a', line, tip)
        self.assertEqual(self.git(self.hosted, 'rev-parse', 'refs/heads/feat/a'), tip)

    def test_merged_and_the_host_deleted_the_branch(self):
        self.merged('feat/a')
        self.git(self.hosted, 'update-ref', '-d', 'refs/heads/feat/a')
        self.assert_removed('feat/a', self.run_script('feat/a')[0], '1')

    def test_branch_behind_the_pr_whose_head_is_not_here(self):
        self.worktree('feat/a')
        other = os.path.join(self.root, 'other')
        self.git(self.root, 'clone', '-q', '-b', 'feat/a', self.hosted, other)
        head = self.commit(other, 'pushed-elsewhere')
        self.git(other, 'push', '-q', 'origin', 'feat/a')
        self.pr('feat/a', head=head)
        refs = self.git(self.main, 'for-each-ref')
        [line] = self.run_script('feat/a')
        self.assert_removed('feat/a', line, '#1' if self.host == 'github.com' else '!1')
        kept = [r for r in refs.splitlines() if not r.endswith('refs/heads/feat/a')]
        self.assertEqual(self.git(self.main, 'for-each-ref').splitlines(), kept)
        self.assertFalse(os.path.exists(os.path.join(self.main, '.git', 'FETCH_HEAD')))

    def test_head_commit_that_cannot_be_fetched(self):
        self.worktree('feat/a')
        self.pr('feat/a')
        self.prs[0]['headRefOid'] = 'ab' * 20
        self.save_prs()
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'could not fetch the head commit')

    def test_extra_local_commit(self):
        wt = self.merged('feat/a')
        self.commit(wt, 'late')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], '1 local commit(s) are not in')

    def test_open(self):
        self.worktree('feat/a')
        self.pr('feat/a', 'OPEN')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], '1 is still open')

    def test_open_again_after_a_merge(self):
        self.merged('feat/a')
        self.pr('feat/a', 'OPEN')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], '2 is still open')

    def test_open_behind_more_than_a_page_of_newer_ones(self):
        self.worktree('feat/a')
        self.pr('feat/a', 'OPEN')
        self.pr('feat/a')
        self.prs += [dict(self.prs[1], number=n) for n in range(3, 103)]
        self.save_prs()
        self.assert_kept('feat/a', self.run_script('feat/a')[0], '1 is still open')

    def test_open_here_and_merged_in_another_repository(self):
        self.worktree('feat/a')
        self.pr('feat/a', 'OPEN')
        self.prs.append(dict(self.prs[0], number=2, state='MERGED', repo=self.host + '/other/repo'))
        self.save_prs()
        self.env['GH_REPO'] = self.host + '/other/repo'
        self.git(self.main, 'remote', 'add', 'upstream', 'git@%s:other/repo.git' % self.host)
        self.assert_kept('feat/a', self.run_script('feat/a')[0], '1 is still open')

    def test_ways_to_write_the_url_of_origin(self):
        self.merged('feat/a')
        # git may not contact origin here, so the default branch check, which comes
        # after the PR lookup, is what keeps the branch
        self.env['GIT_ALLOW_PROTOCOL'] = 'none'
        for url in ('git@%s:example/repo' % self.host, 'git@%s:/example/repo.git' % self.host.upper(),
                    '%s-work:example/repo.git' % self.host, 'ssh://git@%s-work/example/repo.git' % self.host,
                    'ssh://git@%s:443/example/repo.git' % self.ssh_host,
                    'https://%s/example/repo.git' % self.host, 'https://user@%s:443/example/repo/' % self.host):
            with self.subTest(url):
                self.git(self.main, 'remote', 'set-url', 'origin', url)
                self.assert_kept('feat/a', self.run_script('feat/a')[0], 'could be the default branch')

    def test_closed_without_merging(self):
        self.worktree('feat/a')
        self.pr('feat/a', 'CLOSED')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'closed without merging')

    def test_lookup_fails(self):
        self.merged('feat/a')
        open(os.path.join(self.root, 'host-down'), 'w').close()
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'could not look up its PR')

    def test_name_that_needs_encoding(self):
        self.merged('feat/a&b+c#1%20')
        self.assert_removed('feat/a&b+c#1%20', self.run_script('feat/a&b+c#1%20')[0], 'merged in')


class MergedOnGitLab(Merged):
    host = 'gitlab.com'
    ssh_host = 'altssh.gitlab.com'
    pull = 'refs/merge-requests/%d/head'


class Unused(Case):
    def test_never_pushed_with_no_commits(self):
        self.worktree('docs/a', commits=0, push=False)
        self.assert_removed('docs/a', self.run_script('docs/a')[0], 'never pushed, with no commits of its own')

    def test_never_pushed_with_no_commits_after_main_moved_on(self):
        self.worktree('docs/a', commits=0, push=False)
        self.merged('feat/a')
        self.git(self.main, 'fetch', '-q', 'origin')
        self.assert_removed('docs/a', self.run_script('docs/a')[0], 'never pushed')

    def test_never_pushed_after_origin_moved_on_unseen(self):
        self.worktree('docs/a', commits=0, push=False)
        self.merged('feat/a')
        refs = self.git(self.main, 'for-each-ref')
        self.assert_removed('docs/a', self.run_script('docs/a')[0], 'never pushed')
        kept = [r for r in refs.splitlines() if not r.endswith('refs/heads/docs/a')]
        self.assertEqual(self.git(self.main, 'for-each-ref').splitlines(), kept)
        self.assertFalse(os.path.exists(os.path.join(self.main, '.git', 'FETCH_HEAD')))

    def test_never_pushed_after_origin_dropped_its_commit_unseen(self):
        first = self.git(self.main, 'rev-parse', 'main')
        dropped = self.commit(self.main, 'dropped')
        self.git(self.main, 'push', '-q', 'origin', 'main')
        self.worktree('docs/a', commits=0, push=False)
        for now in ('back on a commit that is here', 'on a commit that is not here'):
            with self.subTest(now):
                self.git(self.hosted, 'update-ref', 'refs/heads/main', first)
                if 'not here' in now:
                    self.pr('feat/a', head=first)
                self.assert_kept('docs/a', self.run_script('docs/a')[0], '1 commit(s) that are not on origin')
                self.assertEqual(self.git(self.main, 'rev-parse', 'origin/main'), dropped)

    def test_never_pushed_and_the_commit_on_origin_cannot_be_fetched(self):
        self.worktree('docs/a', commits=0, push=False)
        self.merged('feat/a')
        path = os.path.join(self.root, 'bin', 'git')
        with open(path, 'w') as f:
            f.write('#!/bin/sh\nPATH=${PATH#*:}\ncase "$*" in "fetch "*" origin "*) exit 1 ;; esac\nexec git "$@"\n')
        os.chmod(path, 0o755)
        self.addCleanup(os.remove, path)
        self.assert_kept('docs/a', self.run_script('docs/a')[0], "could not fetch origin's default branch")

    def test_never_pushed_with_a_commit(self):
        self.worktree('docs/a', commits=1, push=False)
        self.assert_kept('docs/a', self.run_script('docs/a')[0], '1 commit(s) that are not on origin')

    def test_never_pushed_with_an_untracked_file(self):
        self.write(self.worktree('docs/a', commits=0, push=False), 'draft.md')
        self.assert_kept('docs/a', self.run_script('docs/a')[0], '1 uncommitted or untracked')

    def test_pushed_without_a_pr(self):
        self.worktree('docs/a', commits=0)
        self.assert_kept('docs/a', self.run_script('docs/a')[0], 'on origin, but has no PR')


class Worktree(Case):
    def test_uncommitted_files(self):
        wt = self.merged('feat/a')
        for change in ('modified', 'staged', 'untracked', 'untracked and hidden by config'):
            with self.subTest(change):
                self.write(wt, 'feat-a-0' if change == 'modified' else 'new/file')
                if change == 'staged':
                    self.git(wt, 'add', 'new/file')
                if 'config' in change:
                    self.git(self.main, 'config', 'status.showUntrackedFiles', 'no')
                self.assert_kept('feat/a', self.run_script('feat/a')[0], '1 uncommitted or untracked')
                self.git(wt, 'reset', '-q', '--hard')
                self.git(wt, 'clean', '-fdq')

    def test_staged_change_that_an_inherited_index_lacks(self):
        wt = self.merged('feat/a')
        clean = os.path.join(self.root, 'clean-index')
        shutil.copy(self.git(wt, 'rev-parse', '--path-format=absolute', '--git-path', 'index'), clean)
        self.write(wt, 'staged')
        self.git(wt, 'add', 'staged')
        os.remove(os.path.join(wt, 'staged'))  # only the index of the worktree has it now
        self.env['GIT_INDEX_FILE'] = clean
        self.assert_kept('feat/a', self.run_script('feat/a')[0], '1 uncommitted or untracked')

    def test_edit_git_is_told_to_ignore(self):
        wt = self.merged('feat/a')
        for flag in ('assume-unchanged', 'skip-worktree'):
            with self.subTest(flag):
                self.git(wt, 'update-index', '--' + flag, 'feat-a-0')
                self.assert_kept('feat/a', self.run_script('feat/a')[0], 'ignore edits to feat-a-0')
                self.git(wt, 'update-index', '--no-' + flag, 'feat-a-0')

    def test_locked(self):
        wt = self.merged('feat/a')
        self.git(self.main, 'worktree', 'lock', '--reason', 'in use', wt)
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'its worktree is locked')

    def test_main_checkout_on_the_branch(self):
        self.merged('feat/a')
        self.git(self.main, 'worktree', 'remove', self.path('feat/a'))
        self.git(self.main, 'switch', '-q', 'feat/a')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'main checkout', folder=False)
        self.assertEqual(self.git(self.main, 'branch', '--show-current'), 'feat/a')

    def test_folder_the_session_started_in(self):
        wt = self.merged('feat/a')
        os.makedirs(os.path.join(wt, '.git-free', 'deep'))
        link = os.path.join(self.root, 'link')
        os.symlink(os.path.join(wt, '.git-free', 'deep'), link)
        for session in (wt, wt + '/', os.path.join(wt, '.git-free', 'deep'), link):
            with self.subTest(session):
                self.assert_kept('feat/a', self.run_script('feat/a', session=session)[0], 'session was started in')

    def test_running_from_inside_the_worktree(self):
        wt = self.merged('feat/a')
        self.assert_kept('feat/a', self.run_script('feat/a', cwd=wt)[0], 'running from its worktree')

    def test_another_worktree_inside(self):
        wt = self.merged('feat/a')
        self.git(self.main, 'worktree', 'add', '-q', '-b', 'feat/b', os.path.join(wt, 'nested', 'b'))
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'another worktree is inside')

    def test_rebase_in_progress(self):
        wt = self.merged('feat/a')
        self.git(wt, '-c', 'sequence.editor=sed -i.bak 1s/pick/edit/', 'rebase', '-q', '-i', 'HEAD~1')
        self.assertEqual(self.git(wt, 'branch', '--show-current'), '')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'may still be in use')

    @unittest.skipIf(os.geteuid() == 0, 'root can delete from a read-only folder')
    def test_git_fails_and_leaves_the_worktree_registered(self):
        # git deletes the folder first, then its record, which is read-only in every case here
        for branch, folder_mode, ignored, start in (
                ('feat/a', 0o755, False, 'partly feat/a: git could not delete all'),
                ('feat/b', 0o555, True, 'partly feat/b: git could not delete all'),
                ('feat/c', 0o555, False, 'kept feat/c: git refused to remove its worktree')):
            with self.subTest(branch):
                wt = self.merged(branch)
                if ignored:
                    self.write(wt, 'nested/file')
                record = os.path.join(self.main, '.git', 'worktrees', os.path.basename(wt))
                for folder, mode in ((wt, folder_mode), (record, 0o555)):
                    self.addCleanup(lambda f=folder: os.path.exists(f) and os.chmod(f, 0o755))
                    os.chmod(folder, mode)
                [line] = self.run_script(branch)
                self.assertTrue(line.startswith(start), line)
                self.assertTrue(self.has_branch(branch))
                self.assertIn(wt, self.git(self.main, 'worktree', 'list'))
                self.assertEqual(os.path.exists(wt), folder_mode == 0o555)
                self.assertFalse(os.path.exists(os.path.join(wt, 'nested', 'file')))

    def test_folder_already_deleted(self):
        shutil.rmtree(self.merged('feat/a'))
        shutil.rmtree(self.merged('feat/b'))
        [line] = self.run_script('feat/a')
        self.assert_removed('feat/a', line, 'missing worktree')
        self.assertIn(self.path('feat/b'), self.git(self.main, 'worktree', 'list'))  # not named, not pruned

    def test_worktree_already_removed(self):
        self.merged('feat/a')
        self.git(self.main, 'worktree', 'remove', self.path('feat/a'))
        self.assert_removed('feat/a', self.run_script('feat/a')[0], 'merged in PR #1')

    def test_both_already_gone(self):
        self.assertEqual(self.run_script('feat/a'), ['gone feat/a: no local branch or worktree with this name'])


class AnotherSession(Case):
    def act_before_removal(self, command, pattern='*"worktree remove "*'):
        """Runs a shell command, in the main checkout, between the checks and `git worktree remove`,
        or right before the git command that matches the pattern."""
        path = os.path.join(self.root, 'bin', 'git')
        with open(path, 'w') as f:
            f.write('#!/bin/sh\nPATH=${PATH#*:}\ncase "$*" in %s) %s >/dev/null ;; esac\nexec git "$@"\n' % (pattern, command))
        os.chmod(path, 0o755)
        self.addCleanup(os.remove, path)

    def test_writes_a_file_after_the_checks(self):
        wt = self.merged('feat/a')
        self.act_before_removal('echo x > "%s/late"' % wt)
        [line] = self.run_script('feat/a')
        self.assert_kept('feat/a', line, 'git refused to remove its worktree')
        self.assertTrue(os.path.exists(os.path.join(wt, 'late')))

    def test_writes_a_file_after_the_checks_that_config_hides(self):
        wt = self.merged('feat/a')
        self.git(self.main, 'config', 'status.showUntrackedFiles', 'no')
        self.act_before_removal('echo x > "%s/late"' % wt)
        [line] = self.run_script('feat/a')
        self.assert_kept('feat/a', line, 'git refused to remove its worktree')
        self.assertTrue(os.path.exists(os.path.join(wt, 'late')))

    def test_commits_after_the_checks(self):
        wt = self.merged('feat/a')
        self.act_before_removal('git -C "%s" commit -q --allow-empty -m late' % wt)
        [line] = self.run_script('feat/a')
        self.assertTrue(line.startswith('partly feat/a: worktree removed, branch kept: it moved'), line)
        self.assertEqual(self.git(self.main, 'log', '-1', '--format=%s', 'feat/a'), 'late')

    def test_commits_as_the_branch_is_deleted(self):
        self.merged('feat/a')
        self.git(self.main, 'config', 'branch.feat/a.remote', 'origin')
        self.act_before_removal('git update-ref refs/heads/feat/a $(git commit-tree -p feat/a -m late feat/a^{tree})',
                                '*"branch -D "*|*"update-ref "*')
        [line] = self.run_script('feat/a')
        self.assertTrue(line.startswith('partly feat/a: worktree removed, branch kept: it moved'), line)
        self.assertEqual(self.git(self.main, 'log', '-1', '--format=%s', 'feat/a'), 'late')
        self.assertEqual(self.git(self.main, 'config', 'branch.feat/a.remote'), 'origin')

    def test_checks_the_branch_out_after_the_checks(self):
        self.merged('feat/a')
        elsewhere = os.path.join(self.root, 'elsewhere')
        self.act_before_removal('git worktree add -q -f "%s" feat/a' % elsewhere)
        [line] = self.run_script('feat/a')
        self.assertTrue(line.startswith('partly feat/a: worktree removed, branch kept: it may still be in use'), line)
        self.assertIn(elsewhere, line)
        self.assertTrue(self.has_branch('feat/a'))


class Run(Case):
    def test_several_branches_each_get_a_line(self):
        for branch in ('feat/a', 'feat/b', 'feat/c', 'feat/other'):
            self.merged(branch)
        self.write(self.path('feat/b'), 'new')
        lines = self.run_script('feat/a', 'feat/b', 'feat/gone', 'feat/c')
        self.assertEqual([line.split(':')[0] for line in lines],
                         ['removed feat/a', 'kept feat/b', 'gone feat/gone', 'removed feat/c'])
        self.assertTrue(self.has_branch('feat/other'))
        self.assertTrue(os.path.exists(self.path('feat/other')))

    def test_settings_of_the_branch_go_with_it(self):
        for branch in ('feat/a', 'feat/b'):
            self.merged(branch)
            self.git(self.main, 'config', 'branch.%s.remote' % branch, 'origin')
        self.assert_removed('feat/a', self.run_script('feat/a')[0], 'merged in')
        self.assertEqual(self.git(self.main, 'config', '--get-regexp', r'^branch\.feat/'), 'branch.feat/b.remote origin')

    def test_inherited_variables_that_name_another_repository(self):
        other = os.path.join(self.root, 'other')
        self.git(self.root, 'init', '-q', other)
        self.commit(other, 'other')
        git_dir = os.path.join(other, '.git')
        for number, inherited in enumerate((
                {'GIT_DIR': git_dir}, {'GIT_WORK_TREE': other}, {'GIT_DIR': git_dir, 'GIT_WORK_TREE': other},
                {'GIT_COMMON_DIR': git_dir}, {'GIT_OBJECT_DIRECTORY': os.path.join(git_dir, 'objects')},
                {'GIT_NAMESPACE': 'other'})):
            with self.subTest(inherited):
                branch = 'feat/%d' % number
                self.merged(branch)
                self.env.update(inherited)
                try:
                    [line] = self.run_script(branch)
                finally:
                    for name in inherited:
                        del self.env[name]
                self.assert_removed(branch, line, 'merged in')

    def test_leaves_the_main_checkout_and_origin_alone(self):
        self.merged('feat/a')
        self.git(self.main, 'switch', '-q', '-c', 'feat/busy')
        self.write(self.main, '.gitignore', 'more\n')
        self.write(self.main, 'untracked')

        def state():
            return [self.git(self.main, 'status', '--porcelain', '-b'), self.git(self.main, 'rev-parse', 'HEAD', 'main'),
                    self.git(self.hosted, 'for-each-ref')]
        before = state()
        os.remove(os.path.join(self.root, 'ssh.log'))
        self.assert_removed('feat/a', self.run_script('feat/a', cwd=self.root + '/repo')[0], 'merged in')
        self.assertEqual(state(), before)
        with open(os.path.join(self.root, 'ssh.log')) as f:
            self.assertNotIn('receive-pack', f.read())  # nothing was pushed

    def test_from_another_worktree(self):
        self.merged('feat/a')
        elsewhere = self.worktree('feat/b')
        self.assert_removed('feat/a', self.run_script('feat/a', cwd=elsewhere, session=elsewhere)[0], 'merged in')

    def test_default_branch(self):
        self.pr('main')
        self.git(self.main, 'switch', '-q', '-c', 'feat/busy')
        self.assert_kept('main', self.run_script('main')[0], 'default branch', folder=False)

    def test_default_branch_that_this_clone_does_not_know(self):
        self.merged('develop')
        self.git(self.hosted, 'symbolic-ref', 'HEAD', 'refs/heads/develop')
        for origin_head, feature in (('out of date', 'feat/a'), ('missing', 'feat/b')):
            with self.subTest(origin_head):
                if origin_head == 'missing':
                    self.git(self.main, 'remote', 'set-head', 'origin', '-d')
                self.merged(feature)
                lines = self.run_script('develop', feature)
                self.assert_kept('develop', lines[0], 'it is a default branch')
                self.assert_removed(feature, lines[1], 'merged in')

    def test_default_branch_that_cannot_be_found(self):
        self.merged('develop')
        with self.subTest('origin does not name one'):
            self.git(self.hosted, 'update-ref', '--no-deref', 'HEAD', 'main')
            self.assert_kept('develop', self.run_script('develop')[0], 'could be the default branch')
        with self.subTest('origin does not answer'):
            self.env['GIT_SSH_COMMAND'] = 'false'
            self.assert_kept('develop', self.run_script('develop')[0], 'could be the default branch')

    def test_names_that_are_not_local_branches(self):
        self.merged('feat/a')
        self.git(self.path('feat/a'), 'switch', '-q', '-c', 'feat/b')
        self.git(self.path('feat/a'), 'switch', '-q', 'feat/a')
        self.assertEqual([line.split(':')[0] for line in self.run_script('@{-1}', 'origin/feat/a', 'feat', 'a b')],
                         ['kept @{-1}', 'gone origin/feat/a', 'gone feat', 'kept a b'])

    def test_host_that_cannot_confirm_a_merge(self):
        self.merged('feat/a')
        for url in ('git@example.com:example/repo.git', '/srv/github/repo.git'):
            with self.subTest(url):
                self.git(self.main, 'remote', 'set-url', 'origin', url)
                self.assert_kept('feat/a', self.run_script('feat/a')[0], 'not on a GitHub or GitLab host')
        self.git(self.main, 'remote', 'remove', 'origin')
        self.assert_kept('feat/a', self.run_script('feat/a')[0], 'no origin remote')

    def test_cannot_start(self):
        for args, cwd in ((['--session-dir', self.main], self.main), (['feat/a'], self.main),
                          (['--session-dir', 'repo', 'feat/a'], self.root),
                          (['--session-dir', self.main, '--all'], self.main),
                          (['--session-dir', self.main, 'feat/a'], self.root)):
            with self.subTest(args):
                r = subprocess.run([BASH, SCRIPT] + args, cwd=cwd, env=self.env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual((r.returncode, r.stdout), (2, ''))
                self.assertTrue(r.stderr.startswith('ERROR: '), r.stderr)


del Case  # a base class, not a test case

if __name__ == '__main__':
    unittest.main()
