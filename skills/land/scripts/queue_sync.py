import os
from pathlib import Path
import subprocess

from queue_github import QueueError, canonical, require


def git(root, *args):
    result = subprocess.run(['git', *args], cwd=root, capture_output=True, timeout=90)
    require(result.returncode == 0, f'git {args[0]} failed')
    return os.fsdecode(result.stdout).rstrip('\n')


def checkouts(base):
    paths = []
    for record in git('.', 'worktree', 'list', '--porcelain', '-z').split('\0\0'):
        fields = record.split('\0')
        if f'branch refs/heads/{base}' in fields:
            paths.append(Path(fields[0].removeprefix('worktree ')))
    return paths


def ensure_clean(root, base, old):
    directory = Path(git(root, 'rev-parse', '--absolute-git-dir'))
    markers = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'REBASE_HEAD', 'BISECT_START',
               'rebase-merge', 'rebase-apply', 'sequencer', 'index.lock')
    require(not any((directory / name).exists() for name in markers), 'Git operation in progress')
    require(not any(line[:1].islower() or line.startswith('S ') for line in git(root, 'ls-files', '-v', '-z').split('\0')),
            'Checkout has hidden tracked changes or sparse paths')
    require(not git(root, 'status', '--porcelain', '-uall', '--ignore-submodules=none'), 'Uncommitted changes')
    require(git(root, 'symbolic-ref', 'HEAD') == f'refs/heads/{base}'
            and git(root, 'rev-parse', 'HEAD') == old, 'Checkout changed during sync')


def realign(root, base, old, tip):
    try:
        git(root, 'switch', '--no-overwrite-ignore', '--detach', tip)
        require(not checkouts(base), 'Branch checked out elsewhere during sync')
        git(root, 'update-ref', '--no-deref', '-m', 'land: align squashed PR', f'refs/heads/{base}', tip, old)
    finally:
        if git(root, 'rev-parse', '--abbrev-ref', 'HEAD') == 'HEAD' and git(root, 'rev-parse', 'HEAD') == tip:
            git(root, 'switch', '--no-overwrite-ignore', '--no-guess', base)


def sync_default(repo, receipt, default):
    base, head, merged = receipt['base'], receipt['head'], receipt['merge_sha']
    result = {'state': 'skipped', 'branch': base}
    try:
        require(base == default, 'Merge target is not the default branch')
        require(not any(os.environ.get(key) for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR')),
                'Git environment overrides the checkout')
        paths = checkouts(base)
        require(len(paths) == 1, 'Expected one checkout of the default branch')
        root = paths[0]
        common = ('rev-parse', '--path-format=absolute', '--git-common-dir')
        require(Path(git(root, *common)).samefile(git('.', *common)), 'Checkout belongs to another repository')
        tracking = f'refs/remotes/origin/{base}'
        require(canonical(git(root, 'remote', 'get-url', 'origin')) == repo, 'Origin differs from the merged repository')
        require(git(root, 'rev-parse', '--symbolic-full-name', '@{upstream}') == tracking, 'Unexpected upstream')
        git(root, 'fetch', '--no-tags', '--no-prune', '--no-write-fetch-head', '--no-recurse-submodules', '--refmap=', 'origin',
            f'refs/heads/{base}:{tracking}')
        tip = git(root, 'rev-parse', tracking)
        git(root, 'merge-base', '--is-ancestor', merged, tip)
        old = git(root, 'rev-parse', 'HEAD')
        result.update(before=old, target=tip)
        ensure_clean(root, base, old)
        if old == tip:
            return result | {'state': 'current'}
        if git(root, 'merge-base', old, tip) == old:
            result['state'] = 'failed'
            git(root, 'merge', '--ff-only', '--no-overwrite-ignore', tip)
            action = 'fast-forward'
        else:
            require(old == head, 'Local commits outside the merged PR')
            parents = git(root, 'show', '-s', '--format=%P', merged).split()
            require(len(parents) == 1, 'Expected a single-parent squash commit')
            tree = git(root, 'merge-tree', '--write-tree', parents[0], head)
            require(tree == git(root, 'rev-parse', merged + '^{tree}'), 'Squash tree differs from the PR')
            backup = f'backup/land-{base}-{head[:12]}'
            git(root, 'branch', '--no-track', backup, old)
            require(git(root, 'rev-parse', f'refs/heads/{backup}') == old, 'Backup verification failed')
            result['backup'] = backup
            ensure_clean(root, base, old)
            result['state'] = 'failed'
            realign(root, base, old, tip)
            action = 'realigned'
        ensure_clean(root, base, tip)
        require(git(root, 'rev-parse', tracking) == tip, 'Upstream moved during sync')
        result['state'] = action
    except (QueueError, OSError, ValueError, subprocess.SubprocessError) as error:
        result['reason'] = str(error) if isinstance(error, QueueError) else type(error).__name__
    return result
