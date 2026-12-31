import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, urlparse


HIGH_RISK_SURFACES = ('migration_schema', 'auth', 'billing', 'public_api_contract', 'live_entrypoint')


class QueueError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise QueueError(message)


def run(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=90)
    require(result.returncode == 0, 'Command failed: ' + result.stderr.strip())
    return result.stdout


def canonical(remote):
    remote = remote.strip()
    if re.fullmatch(r'[\w.-]+/[\w.-]+', remote):
        remote = 'https://github.com/' + remote
    if remote.startswith('git@'):
        remote = 'ssh://' + remote.replace(':', '/', 1)
    parsed = urlparse(remote)
    require(parsed.scheme in ('https', 'ssh') and parsed.hostname and not parsed.password,
            'Use a GitHub HTTPS or SSH repository identity.')
    path = parsed.path.strip('/').removesuffix('.git')
    require(re.fullmatch(r'[\w.-]+/[\w.-]+', path), 'Invalid repository identity.')
    return parsed.hostname.lower() + '/' + path.lower()


def gh(repo, *args):
    host, name = repo.split('/', 1)
    if args[0] == 'api':
        return run(['gh', 'api', '--hostname', host, *args[1:]])
    return run(['gh', *args, '-R', host + '/' + name])


def remote_pr(repo, pr):
    host, name = repo.split('/', 1)
    data = json.loads(gh(repo, 'api', f'repos/{name}/pulls/{pr}'))
    actual = canonical(data['base']['repo']['html_url'])
    require(actual == repo, 'Remote repository changed. Register its canonical identity.')
    return data


def _paginated_json(raw):
    decoder = json.JSONDecoder()
    items = []
    idx = 0
    length = len(raw)
    while idx < length:
        while idx < length and raw[idx].isspace():
            idx += 1
        if idx >= length:
            break
        chunk, idx = decoder.raw_decode(raw, idx)
        if isinstance(chunk, list):
            items.extend(chunk)
        else:
            items.append(chunk)
    return items


def live_checks(repo, pr):
    result = subprocess.run(['gh', 'pr', 'checks', str(pr), '-R', repo, '--json', 'name,bucket'],
                            capture_output=True, text=True, timeout=90)
    if result.returncode == 1 and result.stderr.startswith('no checks reported on the '):
        return []
    raw = result.stdout.strip()
    if result.returncode in (0, 1, 8) and raw.startswith('['):
        checks = json.loads(raw)
        require(result.returncode == 0 or any(c.get('bucket') in ('fail', 'cancel', 'pending') for c in checks),
                'CI read failed without a failed, cancelled or pending check.')
        return checks
    require(False, 'Cannot read live CI: ' + result.stderr.strip())


def verified_probe_text(value):
    if not isinstance(value, str):
        return False
    text = value.strip().strip('.。').strip().lower()
    return bool(text) and text not in {
        'unverified', 'none', 'null', 'n/a', 'na', 'todo', 'tbd', 'pending',
        'skipped', 'false', 'unknown', '未验证', '待验证', '无', '跳过',
    } and not text.startswith(('unverified:', 'unverified ', '未验证'))


def verify_runtime_probe(gate):
    guidance = ' Stop at Ready + handoff; run handoff to release the held permit.'
    require('high_risk_surfaces' in gate and gate['high_risk_surfaces'] is not None,
            'Declare high_risk_surfaces explicitly or use handoff.' + guidance)
    surfaces = gate['high_risk_surfaces']
    require(isinstance(surfaces, bool) or (
        isinstance(surfaces, list) and all(
            isinstance(surface, str) and surface.strip().lower() in HIGH_RISK_SURFACES
            for surface in surfaces
        )), 'high_risk_surfaces must be a boolean or a list containing only: '
        + ', '.join(HIGH_RISK_SURFACES) + '.' + guidance)
    if not surfaces:
        return
    probe = gate.get('runtime_probe')
    if isinstance(probe, dict):
        status_keys = {'verdict', 'status', 'result'}
        statuses_pass = all(
            isinstance(value, str) and value.strip().lower() in {'passed', 'pass', 'verified', 'ok'}
            for key, value in probe.items() if key.strip().lower() in status_keys
        )
        valid = statuses_pass and any(
            verified_probe_text(value) for key, value in probe.items() if key.strip().lower() not in status_keys
        )
    else:
        valid = verified_probe_text(probe)
    require(valid, 'High-risk surfaces require verified live-entrypoint runtime_probe evidence.' + guidance)


def read_authority(repo, pr, gate, *, queue=False):
    try:
        auth = json.loads(Path(gate['authority_evidence']).read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise QueueError('Invalid authority evidence: ' + str(error))
    require(isinstance(auth, dict), 'Authority evidence must be a JSON object.')
    auth_repo = auth.get('repo')
    require(isinstance(auth_repo, str) and bool(auth_repo.strip()), 'Authority evidence repository does not match.')
    normalized_repo = auth_repo.strip().lower() if auth_repo.strip().lower() == repo else canonical(auth_repo)
    require(normalized_repo == repo, 'Authority evidence repository does not match.')
    user_auth = auth.get('user_authorization')
    require(isinstance(user_auth, str) and bool(user_auth.strip()), 'Authority evidence requires user authorization.')
    prs = auth.get('prs')
    wave_scope = auth.get('wave_scope')
    covers_pr = isinstance(prs, list) and any(type(n) is int and n == pr for n in prs)
    if queue:
        require(covers_pr and auth.get('merge_queue_authorized') is True,
                'GitHub queue entry needs explicit authorization for this PR. Hand off the ready PR.')
    covers_wave = isinstance(wave_scope, str) and bool(wave_scope.strip())
    require(covers_pr or covers_wave, 'Authority evidence does not cover this PR.')
    return auth


def verify_explicit_authority(repo, pr, gate):
    auth = read_authority(repo, pr, gate)
    raw_reviewers = gate.get('required_reviewers')
    if raw_reviewers is None:
        raw_reviewers = auth.get('required_reviewers')
    reviewers = []
    if raw_reviewers is not None:
        require(isinstance(raw_reviewers, list) and all(isinstance(r, str) and r.strip() for r in raw_reviewers),
                'Required reviewers must be a list of GitHub logins.')
        reviewers = [r.strip().lower() for r in raw_reviewers]
    approval_required = auth.get('approval_required', True)
    require(isinstance(approval_required, bool), 'Authority approval_required must be a boolean.')
    verify_runtime_probe(gate)
    return {'required_reviewers': reviewers, 'approval_required': approval_required}


def verify_explicit_merge(repo, pr, head_sha, live, gate):
    policy = verify_explicit_authority(repo, pr, gate)
    require(live.get('mergeable') is True and live.get('mergeable_state') == 'clean',
            'PR is not clean and mergeable.')
    name = repo.split('/', 1)[1]
    reviews = _paginated_json(gh(repo, 'api', '--paginate', f'repos/{name}/pulls/{pr}/reviews?per_page=100'))
    latest = {}
    for review in reviews:
        state = review.get('state')
        if state not in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'):
            continue
        login = ((review.get('user') or {}).get('login') or '').strip().lower()
        if login:
            latest[login] = review
    require(not any(rev.get('state') == 'CHANGES_REQUESTED' for rev in latest.values()),
            'PR has unresolved changes requested.')
    approved_on_head = {
        login for login, rev in latest.items()
        if rev.get('state') == 'APPROVED' and rev.get('commit_id') == head_sha
    }
    if policy['required_reviewers']:
        require(set(policy['required_reviewers']).issubset(approved_on_head),
                'Required reviewer approval on current head is missing.')
    elif policy['approval_required']:
        require(bool(approved_on_head), 'Current head lacks an approved review.')


def live_base_tip(repo, branch):
    name = repo.split('/', 1)[1]
    data = json.loads(gh(repo, 'api', f'repos/{name}/git/ref/heads/{quote(branch, safe="")}'))
    require(data.get('ref') == 'refs/heads/' + branch, 'Target reference does not match the registered branch.')
    obj = data.get('object') or {}
    sha = obj.get('sha')
    require(obj.get('type') == 'commit' and isinstance(sha, str) and sha,
            'Target reference does not identify a commit.')
    return sha


def merge_queue_status(repo, pr, branch):
    owner, name = repo.split('/', 2)[1:3]
    query = (
        'query($owner:String!,$name:String!,$branch:String!,$pr:Int!){'
        'repository(owner:$owner,name:$name){'
        'mergeQueue(branch:$branch){id} '
        'pullRequest(number:$pr){id isInMergeQueue mergeQueueEntry{id position state pullRequest{headRefOid}}}}}'
    )
    raw = gh(repo, 'api', 'graphql', '-f', f'query={query}',
             '-f', f'owner={owner}', '-f', f'name={name}', '-f', f'branch={branch}', '-F', f'pr={pr}')
    payload = json.loads(raw)
    require(not payload.get('errors'), 'Merge queue query failed: ' + json.dumps(payload.get('errors')))
    repo_data = (payload.get('data') or {}).get('repository') or {}
    require('mergeQueue' in repo_data, 'Cannot determine the GitHub merge queue policy.')
    mq = repo_data['mergeQueue']
    pr_data = repo_data.get('pullRequest') or {}
    return {
        'enabled': bool(mq and mq.get('id')),
        'pr_id': pr_data.get('id'),
        'in_queue': bool(pr_data.get('isInMergeQueue')),
        'entry': pr_data.get('mergeQueueEntry'),
    }


def enqueue_merge_queue(repo, pr_id, head_sha):
    require(isinstance(pr_id, str) and pr_id, 'Missing pull request node id for merge queue.')
    mutation = (
        'mutation($prId:ID!,$head:GitObjectID!){'
        'enqueuePullRequest(input:{pullRequestId:$prId,expectedHeadOid:$head}){'
        'mergeQueueEntry{id position state pullRequest{headRefOid}}}}'
    )
    raw = gh(repo, 'api', 'graphql', '-f', f'query={mutation}',
             '-f', f'prId={pr_id}', '-f', f'head={head_sha}')
    payload = json.loads(raw)
    require(not payload.get('errors'), 'Merge queue enqueue failed: ' + json.dumps(payload.get('errors')))
    entry = ((payload.get('data') or {}).get('enqueuePullRequest') or {}).get('mergeQueueEntry')
    require(isinstance(entry, dict) and entry.get('id'), 'Merge queue enqueue returned no queue entry.')
    entry_head = (entry.get('pullRequest') or {}).get('headRefOid')
    require(entry_head == head_sha, 'Merge queue entry head does not match expected head.')
    return entry


def merge_queue_receipt(item, entry, gate_sha256, queue_source='unknown'):
    entry_head = (entry.get('pullRequest') or {}).get('headRefOid')
    require(entry_head == item['head'], 'Merge queue entry head does not match delivery head.')
    return {
        'outcome': 'merge-queued', 'head': item['head'], 'base': item['base'],
        'entry_id': entry.get('id'), 'queue_position': entry.get('position'),
        'queue_state': entry.get('state'), 'queue_source': queue_source,
        'executor': item['executor'], 'version': item['version'],
        'gate_sha256': gate_sha256,
    }


def merged_receipt(item, prior, live):
    from_merge_queue = (
        item['state'] == 'withdrawn'
        and prior.get('outcome') == 'merge-queued'
        and prior.get('head') == item['head']
        and prior.get('base') == item['base']
    )
    external = item['state'] in ('registered', 'queued', 'held') or (
        item['state'] == 'withdrawn'
        and prior.get('outcome') == 'ready-only'
        and prior.get('head') == item['head']
    ) or from_merge_queue
    require(external or item['state'] in ('submitting', 'uncertain'), 'No held permit, submission, or ready-only handoff exists to reconcile.')
    require(live['merged'] and live['head']['sha'] == item['head'] and live.get('merge_commit_sha'), 'Merge is unconfirmed. Permit remains reserved.')
    require(live['base']['ref'] == item['base'], 'Merged PR target differs from the registered target. Preserve state and investigate.')
    gate_sha256 = prior['gate_sha256'] if from_merge_queue and prior.get('gate_sha256') else hashlib.sha256((item['gate'] or '').encode()).hexdigest()
    receipt = {
        'head': item['head'], 'base': live['base']['ref'], 'merge_sha': live['merge_commit_sha'],
        'source': 'external' if external else 'controlled', 'executor': item['executor'],
        'version': item['version'], 'gate_sha256': gate_sha256,
    }
    if from_merge_queue:
        receipt['entry_id'] = prior.get('entry_id')
        receipt['queue_source'] = prior.get('queue_source', 'unknown')
    return receipt, external


def submit_merge_queue(item, mq):
    entry = mq.get('entry') or {}
    if mq['in_queue'] and (entry.get('pullRequest') or {}).get('headRefOid') == item['head']:
        return entry, 'adopted-existing'
    return enqueue_merge_queue(item['repo'], mq['pr_id'], item['head']), 'submitted'


def verify_live_ci(item, live, gate):
    repo = item['repo']
    if gate.get('authority') == 'personal-land' or gate.get('no_checks_accepted') is True:
        owner = live['base']['repo'].get('owner') or {}
        login = (json.loads(gh(repo, 'api', 'user')).get('login') or '').lower()
        owner_login = (owner.get('login') or '').lower()
        require(owner.get('type') == 'User' and login != ''
                and owner_login == login and repo.split('/')[1].lower() == login,
                'Personal land requires the gh login to be the repository owner.')
    checks = live_checks(repo, item['pr'])
    require(all(check.get('bucket') in ('pass', 'skipping') for check in checks), 'Live CI is not green.')
    require(gate.get('full_ci_passed') is bool(checks), 'CI evidence differs from live checks. Observe again.')


def verify_merge_ready(item, live, gate):
    if gate['authority'] == 'explicit-merge':
        verify_explicit_merge(item['repo'], item['pr'], item['head'], live, gate)
    verify_live_ci(item, live, gate)
    require(live_base_tip(item['repo'], item['base']) == gate['base_sha'], 'Base changed. Assess impact and authorize the new base.')
    mq = merge_queue_status(item['repo'], item['pr'], item['base'])
    if mq['enabled']:
        read_authority(item['repo'], item['pr'], gate, queue=True)
    return mq


def find_merge_queue_entry(item):
    mq = merge_queue_status(item['repo'], item['pr'], item['base'])
    entry = mq.get('entry') or {}
    if mq['enabled'] and mq['in_queue'] and (entry.get('pullRequest') or {}).get('headRefOid') == item['head']:
        return entry
    return None
