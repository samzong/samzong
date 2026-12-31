import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(os.environ.get('LAND_QUEUE_SOURCE', Path(__file__).with_name('land-queue.py')))
SPEC = importlib.util.spec_from_file_location('land_queue', SOURCE)
Q = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(Q)
CLI_SPEC = importlib.util.spec_from_file_location('queue_cli', SOURCE.with_name('queue_cli.py'))
CLI = importlib.util.module_from_spec(CLI_SPEC)
CLI_SPEC.loader.exec_module(CLI)
FAKE_GH = '''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
import time
p = Path(os.environ['QUEUE_REMOTE'])
args = sys.argv[1:]
with p.with_suffix('.calls').open('a') as f:
    f.write(json.dumps(args) + '\\n')
data = json.loads(p.read_text())
if 'merge' in args:
    with p.with_suffix('.submissions').open('a') as f:
        f.write('submit\\n')
    time.sleep(0.5)
    data['merged'] = True
    data['state'] = 'closed'
    data['merge_commit_sha'] = 'c' * 40
    if os.environ.get('QUEUE_MERGED_BASE'):
        data['base']['ref'] = os.environ['QUEUE_MERGED_BASE']
    p.write_text(json.dumps(data))
    if os.environ.get('QUEUE_DROP_RESPONSE'):
        sys.exit(1)
    print('merged')
elif any('/git/ref/' in arg for arg in args):
    if os.environ.get('QUEUE_REF_FAILURE'):
        sys.exit(1)
    print(Path(os.environ['QUEUE_REF']).read_text())
elif 'checks' in args:
    checks_json = os.environ.get('QUEUE_CHECKS') or '[{"name":"ci","bucket":"pass"}]'
    rc = int(os.environ.get('QUEUE_CHECKS_RC', '0'))
    print(checks_json)
    sys.exit(rc)
elif 'graphql' in args:
    mq_enabled = bool(os.environ.get('QUEUE_MERGE_QUEUE'))
    q_arg = next((a for a in args if a.startswith('query=')), '')
    if 'enqueuePullRequest' in q_arg:
        with p.with_suffix('.submissions').open('a') as f:
            f.write('enqueue\\n')
        data['in_merge_queue'] = True
        p.write_text(json.dumps(data))
        if os.environ.get('QUEUE_DROP_RESPONSE'):
            sys.exit(1)
        entry = {'id': 'MQE_1', 'position': 1, 'state': 'QUEUED', 'headCommit': None, 'pullRequest': {'headRefOid': data['head']['sha']}}
        print(json.dumps({'data': {'enqueuePullRequest': {'mergeQueueEntry': entry}}}))
    else:
        in_q = bool(data.get('in_merge_queue'))
        entry = {'id': 'MQE_1', 'position': 1, 'state': 'AWAITING_CHECKS', 'headCommit': {'oid': 'f' * 40}, 'pullRequest': {'headRefOid': data['head']['sha']}} if in_q else None
        print(json.dumps({'data': {'repository': {
            'mergeQueue': {'id': 'MQ_1'} if mq_enabled else None,
            'pullRequest': {'id': 'PR_1', 'isInMergeQueue': in_q, 'mergeQueueEntry': entry},
        }}}))
elif any('/reviews' in arg for arg in args):
    print(os.environ.get('QUEUE_REVIEWS', '[]'))
elif args[-1] == 'user':
    print('{"login":"samzong"}')
elif 'create' in args:
    data['draft'] = True
    p.write_text(json.dumps(data))
    print(data['html_url'])
else:
    if os.environ.get('QUEUE_DROP_READ') and data['merged']:
        sys.exit(1)
    print(json.dumps(data))
'''


class QueueFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ.get('LAND_TEST_ROOT'))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / 'queue.sqlite3'
        self.proof = self.root / 'proof'
        self.proof.write_text('Isolated test state. No production executors exist here.')
        Q.initialize(self.db, self.proof)
        self.remote = self.root / 'remote.json'
        self.live = {'state': 'open', 'merged': False, 'draft': False,
                     'html_url': 'https://github.com/samzong/repo/pull/1',
                     'head': {'sha': 'a' * 40}, 'base': {'sha': 'b' * 40, 'ref': 'main',
                     'repo': {'html_url': 'https://github.com/samzong/repo',
                              'owner': {'login': 'samzong', 'type': 'User'}}}}
        self.remote.write_text(json.dumps(self.live))
        self.ref_file = self.root / 'ref.json'
        self.tip = {'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': 'b' * 40}}
        self.ref_file.write_text(json.dumps(self.tip))
        self.ready = self.root / 'ready.json'
        self.ready.write_text(json.dumps({'review_tier': 'T1', 'entry_verified': True,
            'head': 'a' * 40, 'independent_packet': str(self.proof),
            'local_evidence': str(self.proof), 'authority_evidence': str(self.proof),
            'local_gates_passed': True, 'full_ci_passed': True, 'blockers_resolved': True, 'independent_review_passed': True}))
        executable = self.root / 'gh'
        executable.write_text(FAKE_GH)
        executable.chmod(0o755)
        self.environment = patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'],
                                      QUEUE_REMOTE=str(self.remote), QUEUE_REF=str(self.ref_file))
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def delivery(self, pr=1, repo='github.com/samzong/repo'):
        with patch.object(Q, 'remote_pr', return_value=self.live):
            item = Q.register(self.db, repo, pr, 'head-session', 'build-session')
            Q.enqueue(self.db, item['id'], [], self.ready)
        return item['id']

    def claim(self, delivery):
        return Q.claim(self.db, delivery, 1, 'build-session')

    def authorize(self, delivery, token, base_sha='b' * 40):
        gate = json.loads(self.ready.read_text()) | {'base_sha': base_sha, 'authority': 'personal-land'}
        file = self.root / 'gate.json'
        file.write_text(json.dumps(gate))
        Q.authorize(self.db, delivery, token, file)
        body = self.root / 'body'
        body.write_text('Test body.\n\nAuto-merged-by: agent\n')
        return body
