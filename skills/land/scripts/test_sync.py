import json
import os
import subprocess
from unittest.mock import patch

import queue_sync
from queue_fixture import Q, QueueFixture
from queue_sync import sync_default


class DefaultBranchSync(QueueFixture):
    def git(self, *args, data=None):
        return subprocess.check_output(['git', *args], input=data, text=True).strip()

    def commit(self, tree, parent, label):
        return self.git('commit-tree', tree, '-p', parent, '-m', label)

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        if any(os.environ.get(key) for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR')):
            self.fail('Run Git fixtures without checkout overrides')
        self.local = self.root / 'checkout'
        self.local.mkdir()
        os.chdir(self.local)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Tester')
        self.git('config', 'user.email', 'tester@example.invalid')
        self.git('remote', 'add', 'origin', str(self.root / 'upstream'))
        self.git('config', 'branch.main.remote', 'origin')
        self.git('config', 'branch.main.merge', 'refs/heads/main')
        empty = self.git('mktree', data='')
        base = self.git('commit-tree', empty, '-m', 'base')
        blob = self.git('hash-object', '-w', '--stdin', data='merged')
        tree = self.git('mktree', data=f'100644 blob {blob}\tfile\n')
        self.head = self.commit(tree, base, 'feature')
        self.tip = self.commit(tree, base, 'squash')
        self.git('update-ref', 'HEAD', base)
        self.git('reset', '--keep', self.tip)
        self.git('clone', '--quiet', '--bare', '.', '../upstream')
        self.git('fetch', '--quiet', 'origin')
        self.git('reset', '--keep', self.head)
        (self.local / '.git/info/exclude').write_text('file\n')
        self.receipt = {'base': 'main', 'head': self.head, 'merge_sha': self.tip}

    def sync(self):
        with patch('queue_sync.canonical', return_value='github.com/owner/repo'):
            return sync_default('github.com/owner/repo', self.receipt, 'main')

    def test_squash_retains_original_history(self):
        result = self.sync()
        self.assertEqual(self.head, self.git('rev-parse', result['backup']))
        self.assertEqual(self.tip, self.git('rev-parse', 'main'))
        self.assertEqual('main', self.git('branch', '--show-current'))
        self.assertEqual('current', self.sync()['state'])

    def test_preserve_extra_commit_even_with_identical_tree(self):
        extra = self.commit('HEAD^{tree}', self.head, 'local')
        self.git('reset', '--keep', extra)
        self.assertEqual('skipped', self.sync()['state'])
        self.assertEqual(extra, self.git('rev-parse', 'main'))

    def test_local_changes_and_ignored_collisions_survive(self):
        file = self.local / 'file'
        file.write_text('local')
        self.git('add', 'file')
        self.assertEqual('skipped', self.sync()['state'])
        self.assertEqual('local', self.git('show', ':file'))
        self.git('restore', '--staged', '--worktree', 'file')
        self.git('reset', '--keep', 'HEAD^')
        file.write_text('ignored')
        self.assertEqual('failed', self.sync()['state'])
        self.assertEqual('ignored', file.read_text())
        file.unlink()
        self.assertEqual('fast-forward', self.sync()['state'])
        self.assertEqual('merged', file.read_text())

    def test_advance_during_realign_keeps_the_concurrent_commit(self):
        extra = self.commit('HEAD^{tree}', self.head, 'concurrent')
        run = queue_sync.git

        def advance(root, *args):
            if args[0] == 'update-ref':
                self.git('update-ref', 'refs/heads/main', extra, self.head)
            return run(root, *args)

        with patch('queue_sync.git', side_effect=advance):
            self.assertEqual('failed', self.sync()['state'])
        self.assertEqual('main', self.git('branch', '--show-current'))
        self.assertEqual(extra, self.git('rev-parse', 'HEAD'))

    def test_wrong_squash_tree_leaves_the_branch_untouched(self):
        other = self.commit('HEAD~1^{tree}', self.head, 'different')
        self.git('reset', '--keep', other)
        self.receipt['head'] = other
        self.assertEqual('skipped', self.sync()['state'])
        self.assertEqual(other, self.git('rev-parse', 'HEAD'))

    def test_failed_sync_cannot_reopen_a_confirmed_merge(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        body = self.authorize(delivery, token)
        self.live['base']['repo']['default_branch'] = 'main'
        self.remote.write_text(json.dumps(self.live))
        result = Q.merge(self.db, delivery, token, body)
        self.assertEqual('skipped', result['local_sync']['state'])
        self.assertEqual('merged', Q.reconcile(self.db, delivery)['state'])
        self.assertEqual(self.head, self.git('rev-parse', 'HEAD'))
