import json
import os
import shutil
import subprocess
import unittest
from unittest.mock import patch

from queue_fixture import CLI, Q, QueueFixture


def run_js(program, scenario):
    runner = """
const scenario = JSON.parse(process.argv[1]);
const program = eval('(' + process.argv[2] + ')');
const ctx = {
  now: scenario.now || Date.now(),
  read: async (key) => {
    if (scenario.readError === key) throw new Error('boom:' + key);
    return { value: (scenario.reads || {})[key] || {} };
  },
  exec: async ({ command, args }) => {
    if (scenario.execError) throw new Error('exec-boom');
    const key = command + ' ' + args.slice(0, 2).join(' ');
    return (scenario.execs || {})[key] || { exitCode: 1, stdout: '', stderr: 'missing' };
  }
};
Promise.resolve(program({ ctx })).then((out) => {
  process.stdout.write(JSON.stringify(out));
}).catch((err) => {
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
});
"""
    res = subprocess.run(
        ['node', '-e', runner, json.dumps(scenario), program],
        capture_output=True, text=True, timeout=10,
    )
    if res.returncode != 0:
        raise AssertionError(res.stderr)
    return json.loads(res.stdout)


class OrgAndAutomationContracts(QueueFixture):
    def setUp(self):
        super().setUp()
        self.live['base']['repo']['html_url'] = 'https://github.com/org/repo'
        self.live['mergeable'] = True
        self.live['mergeable_state'] = 'clean'
        self.remote.write_text(json.dumps(self.live))
        self.auth = self.root / 'authority.json'
        self.auth.write_text(json.dumps({
            'repo': 'github.com/org/repo',
            'prs': [1],
            'user_authorization': 'Approved batch merge for org/repo',
            'required_reviewers': ['micosjanf'],
        }))
        self.gate = self.root / 'gate.json'
        self.body = self.root / 'body'
        self.body.write_text('Org PR change.\n\nAuto-merged-by: agent\n')

    def prepare_org_held(self, reviews=None, allow_queue=False):
        if allow_queue:
            self.auth.write_text(json.dumps(json.loads(self.auth.read_text()) | {'merge_queue_authorized': True}))
        with patch.object(Q, 'remote_pr', return_value=self.live):
            item = Q.register(self.db, 'github.com/org/repo', 1, 'head-session', 'build-session')
            Q.enqueue(self.db, item['id'], [], self.ready)
        token = Q.claim(self.db, item['id'], 1, 'build-session')['token']
        gate_data = {
            'head': 'a' * 40,
            'base_sha': 'b' * 40,
            'review_tier': 'T2', 'entry_verified': True, 'failure_path_verified': True,
            'authority': 'explicit-merge',
            'high_risk_surfaces': [],
            'authority_evidence': str(self.auth),
            'independent_packet': str(self.proof),
            'local_evidence': str(self.proof),
            'local_gates_passed': True,
            'full_ci_passed': True,
            'blockers_resolved': True,
            'independent_review_passed': True,
        }
        self.gate.write_text(json.dumps(gate_data))
        if reviews is not None:
            os.environ['QUEUE_REVIEWS'] = json.dumps(reviews)
            self.addCleanup(os.environ.pop, 'QUEUE_REVIEWS', None)
        Q.authorize(self.db, item['id'], token, self.gate)
        return item['id'], token

    def test_explicit_authority_rejects_mismatched_repo_or_pr(self):
        with patch.object(Q, 'remote_pr', return_value=self.live):
            did = Q.register(self.db, 'github.com/org/repo', 1, 'head-session', 'build-session')['id']
            Q.enqueue(self.db, did, [], self.ready)
        token = Q.claim(self.db, did, 1, 'build-session')['token']
        bad = {'repo': 'https://github.com/other/repo', 'prs': [1], 'user_authorization': 'ok'}
        self.auth.write_text(json.dumps(bad))
        self.gate.write_text(json.dumps({
            'review_tier': 'T1', 'entry_verified': True,
            'head': 'a' * 40, 'base_sha': 'b' * 40, 'authority': 'explicit-merge',
            'high_risk_surfaces': [],
            'authority_evidence': str(self.auth), 'independent_packet': str(self.proof),
            'local_evidence': str(self.proof), 'local_gates_passed': True,
            'full_ci_passed': True, 'blockers_resolved': True, 'independent_review_passed': True,
        }))
        with self.assertRaisesRegex(Q.QueueError, 'repository does not match'):
            Q.authorize(self.db, did, token, self.gate)
        self.auth.write_text(json.dumps({'repo': 'github.com/org/repo', 'prs': [99], 'user_authorization': 'ok'}))
        with self.assertRaisesRegex(Q.QueueError, 'does not cover this PR'):
            Q.authorize(self.db, did, token, self.gate)

    def test_runtime_probe_rejections_in_authorize_and_merge(self):
        did, token = self.prepare_org_held()
        with Q.database(self.db) as db:
            authorized = json.loads(Q.row(db, did)['gate'])
        invalid = [
            {}, {'high_risk_surfaces': None}, {'high_risk_surfaces': ['unknown']},
            {'high_risk_surfaces': ['']}, {'high_risk_surfaces': [1]},
            {'high_risk_surfaces': 'auth'}, {'high_risk_surfaces': 1},
        ]
        probes = [None, '', '  ', 'unverified', ' Unverified. ', 'TBD', 'pending',
                  'unverified: command pending', 'unverified output', '未验证入口',
                  '无。', {}, {'status': 'passed'}, {'status': False, 'output': '200 OK'},
                  {'verdict': 'pending', 'output': '200 OK'}, {'output': 'TBD'},
                  {'result': 'ok', 'output': 'unverified'},
                  {'Result': 'failed'}, {'Status': 'passed'},
                  {'status': 'passed', 'Verdict': 'failed'},
                  {' status ': 'passed'}, {' STATUS ': 'failed', 'output': '200 OK'},
                  [], True, 0]
        for surface in ('migration_schema', 'auth', 'billing', 'public_api_contract', 'live_entrypoint', True):
            invalid.extend({'high_risk_surfaces': [surface] if isinstance(surface, str) else surface,
                            'runtime_probe': probe} for probe in probes)
        for fields in invalid:
            with self.subTest(fields=fields):
                gate = {key: value for key, value in authorized.items() if key != 'high_risk_surfaces'}
                gate.update(fields)
                self.gate.write_text(json.dumps(gate))
                with self.assertRaisesRegex(Q.QueueError, r'Ready \+ handoff.*run handoff'):
                    Q.authorize(self.db, did, token, self.gate)
                with Q.database(self.db) as db:
                    db.execute('UPDATE deliveries SET gate=? WHERE id=?', (json.dumps(gate), did))
                with self.assertRaisesRegex(Q.QueueError, r'Ready \+ handoff.*run handoff'):
                    Q.merge(self.db, did, token, self.body)
                with Q.database(self.db) as db:
                    self.assertEqual('held', Q.row(db, did)['state'])
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def assert_runtime_probe_merges(self, fields):
        did, token = self.prepare_org_held()
        gate = json.loads(self.gate.read_text())
        gate.update(fields)
        self.gate.write_text(json.dumps(gate))
        self.assertTrue(Q.authorize(self.db, did, token, self.gate)['authorized'])
        reviews = [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]
        with patch.dict(os.environ, QUEUE_REVIEWS=json.dumps(reviews)):
            self.assertEqual('merged', Q.merge(self.db, did, token, self.body)['state'])
        self.assertEqual(1, len(self.remote.with_suffix('.submissions').read_text().splitlines()))

    def test_runtime_probe_text_allows_merge(self):
        self.assert_runtime_probe_merges({'high_risk_surfaces': [' Auth '],
                                         'runtime_probe': 'POST /login returned 200; session read returned user id.'})

    def test_runtime_probe_structured_allows_merge(self):
        self.assert_runtime_probe_merges({'high_risk_surfaces': True,
                                         'runtime_probe': {'status': 'passed', 'result': 'OK',
                                                           'command': 'curl localhost:8080/health',
                                                           'observed': '200 OK'}})

    def test_no_high_risk_surfaces_list_allows_merge(self):
        self.assert_runtime_probe_merges({'high_risk_surfaces': []})

    def test_no_high_risk_surfaces_false_allows_merge(self):
        self.assert_runtime_probe_merges({'high_risk_surfaces': False})

    def test_explicit_merge_preflight_keeps_held_on_rejection(self):
        did, token = self.prepare_org_held()
        cases = [
            ('no_reviews', 'clean', []),
            ('stale_head', 'clean', [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': '0' * 40}]),
            ('wrong_reviewer', 'clean', [{'user': {'login': 'other'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]),
            ('changes_requested', 'clean', [
                {'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40},
                {'user': {'login': 'colleague'}, 'state': 'CHANGES_REQUESTED', 'commit_id': 'a' * 40},
            ]),
            ('not_clean', 'blocked', [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]),
        ]
        for label, mstate, revs in cases:
            with self.subTest(label=label):
                self.live['mergeable_state'] = mstate
                self.remote.write_text(json.dumps(self.live))
                with patch.dict(os.environ, QUEUE_REVIEWS=json.dumps(revs)):
                    with self.assertRaises(Q.QueueError):
                        Q.merge(self.db, did, token, self.body)
                with Q.database(self.db) as db:
                    self.assertEqual('held', Q.row(db, did)['state'])
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_explicit_merge_succeeds_after_superseded_changes_requested(self):
        did, token = self.prepare_org_held()
        reviews = [
            {'user': {'login': 'micosjanf'}, 'state': 'CHANGES_REQUESTED', 'commit_id': '9' * 40},
            {'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40},
        ]
        with patch.dict(os.environ, QUEUE_REVIEWS=json.dumps(reviews)):
            merged = Q.merge(self.db, did, token, self.body)
        self.assertEqual('merged', merged['state'])
        self.assertEqual('controlled', merged['receipt']['source'])
        self.assertEqual(1, len(self.remote.with_suffix('.submissions').read_text().splitlines()))

    def test_live_checks_reads_json_on_failure_exit_code(self):
        with patch.dict(os.environ, QUEUE_CHECKS='[{"name":"ci","bucket":"fail"}]', QUEUE_CHECKS_RC='1'):
            checks = Q.live_checks('github.com/org/repo', 1)
        self.assertEqual([{'name': 'ci', 'bucket': 'fail'}], checks)

    def test_reconcile_accepts_registered_and_queued_external_merges(self):
        external = json.loads(json.dumps(self.live))
        external.update(merged=True, state='closed', merge_commit_sha='c' * 40)
        for enqueue_it in (False, True):
            pr_num = 10 + int(enqueue_it)
            with patch.object(Q, 'remote_pr', return_value=self.live):
                did = Q.register(self.db, 'github.com/org/repo', pr_num, 'head-session', 'build-session')['id']
                if enqueue_it:
                    Q.enqueue(self.db, did, [], self.ready)
            self.remote.write_text(json.dumps(external))
            res = Q.reconcile(self.db, did)
            self.assertEqual('merged', res['state'])
            self.assertEqual('external', res['receipt']['source'])

    @unittest.skipUnless(shutil.which('node'), 'requires node')
    def test_observe_automation_handles_errors_and_failed_checks(self):
        with patch.object(Q, 'remote_pr', return_value=self.live):
            did = Q.register(self.db, 'github.com/org/repo', 1, 'head-session', 'build-session')['id']
        reg = CLI.observe_automation(vars(Q), self.db, did, expect_group=True)
        program = reg['command']['program']
        self.assertGreater(reg['command']['expiresAt'], 0)
        base_scenario = {
            'now': int(reg['command']['expiresAt']),
            'reads': {'session.group': {'value': 'yes'}, 'github.workflowRuns': {'status': 'empty'}},
            'execs': {
                'gh pr view': {'exitCode': 0, 'stdout': json.dumps({'state': 'OPEN', 'headRefOid': 'a' * 40, 'mergeable': 'MERGEABLE'}), 'stderr': ''},
                'gh pr checks': {'exitCode': 1, 'stdout': '[{"name":"ci","bucket":"fail"}]', 'stderr': ''},
            },
        }
        res_fail = run_js(program, base_scenario)
        self.assertIn('finish land', res_fail['resumeText'])
        err_scenario = dict(base_scenario, readError='github.workflowRuns')
        self.assertIs(run_js(program, err_scenario), False)
        pending_scenario = json.loads(json.dumps(base_scenario))
        pending_scenario['execs']['gh pr checks'] = {'exitCode': 8, 'stdout': '[{"name":"ci","bucket":"pending"}]', 'stderr': ''}
        self.assertIs(run_js(program, pending_scenario), False)

    @unittest.skipUnless(shutil.which('node'), 'requires node')
    def test_approval_automation_requires_handoff_and_current_head_clean(self):
        did, token = self.prepare_org_held()
        with self.assertRaises(Q.QueueError):
            CLI.approval_automation(vars(Q), self.db, did, reviewers=['micosjanf'])
        Q.handoff(self.db, did, token)
        program = CLI.approval_automation(vars(Q), self.db, did, reviewers=['micosjanf'])['command']['program']
        stale_pr = {
            'state': 'OPEN', 'headRefOid': 'a' * 40, 'isDraft': False, 'mergeStateStatus': 'CLEAN',
            'statusCheckRollup': [{'status': 'COMPLETED', 'conclusion': 'SUCCESS'}],
            'reviews': [{'author': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit': {'oid': '0' * 40}}],
        }
        self.assertIs(run_js(program, {'execs': {'gh pr view': {'exitCode': 0, 'stdout': json.dumps(stale_pr)}}}), False)
        good_pr = json.loads(json.dumps(stale_pr))
        good_pr['reviews'][0]['commit']['oid'] = 'a' * 40
        res = run_js(program, {'execs': {'gh pr view': {'exitCode': 0, 'stdout': json.dumps(good_pr)}}})
        self.assertIn('explicit-merge', res['resumeText'])
        status_ctx_ok = json.loads(json.dumps(good_pr))
        status_ctx_ok['statusCheckRollup'] = [{'state': 'SUCCESS'}]
        res_ok = run_js(program, {'execs': {'gh pr view': {'exitCode': 0, 'stdout': json.dumps(status_ctx_ok)}}})
        self.assertIn('explicit-merge', res_ok['resumeText'])
        status_ctx_pend = json.loads(json.dumps(good_pr))
        status_ctx_pend['statusCheckRollup'] = [{'state': 'PENDING'}]
        self.assertIs(run_js(program, {'execs': {'gh pr view': {'exitCode': 0, 'stdout': json.dumps(status_ctx_pend)}}}), False)
        status_ctx_fail = json.loads(json.dumps(good_pr))
        status_ctx_fail['statusCheckRollup'] = [{'state': 'FAILURE'}]
        res_fail = run_js(program, {'execs': {'gh pr view': {'exitCode': 0, 'stdout': json.dumps(status_ctx_fail)}}})
        self.assertIn('CI failed', res_fail['resumeText'])

    @patch.dict(os.environ, QUEUE_MERGE_QUEUE='1')
    def test_merge_permission_alone_cannot_enqueue_on_github(self):
        reviews = [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]
        did, token = self.prepare_org_held(reviews=reviews)
        with self.assertRaises(Q.QueueError):
            Q.merge(self.db, did, token, self.body)
        self.assertFalse(self.remote.with_suffix('.submissions').exists())
        self.assertEqual('withdrawn', Q.handoff(self.db, did, token)['state'])

    def test_merge_queue_enqueues_releases_permit_and_reconciles_merge(self):
        reviews = [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]
        did, token = self.prepare_org_held(reviews=reviews, allow_queue=True)
        with patch.dict(os.environ, QUEUE_MERGE_QUEUE='1'):
            res = Q.merge(self.db, did, token, self.body)
        self.assertTrue(res['merge_queued'])
        self.assertEqual(res['state'], 'withdrawn')
        self.assertEqual(res['receipt']['outcome'], 'merge-queued')
        self.assertEqual(res['receipt']['entry_id'], 'MQE_1')
        self.assertEqual(res['receipt']['queue_source'], 'submitted')
        empty_sha = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
        self.assertNotEqual(res['receipt']['gate_sha256'], empty_sha)
        with Q.database(self.db) as db:
            self.assertIsNone(Q.row(db, did)['token'])
        self.live.update({'merged': True, 'state': 'closed', 'merge_commit_sha': 'd' * 40})
        self.remote.write_text(json.dumps(self.live))
        rec = Q.reconcile(self.db, did)
        self.assertEqual(rec['state'], 'merged')
        self.assertEqual(rec['receipt']['merge_sha'], 'd' * 40)
        self.assertEqual(rec['receipt']['gate_sha256'], res['receipt']['gate_sha256'])
        self.assertEqual(rec['receipt']['entry_id'], 'MQE_1')
        self.assertEqual(rec['receipt']['queue_source'], 'submitted')
        self.assertEqual(rec['receipt']['source'], 'external')

    def test_merge_queue_dropped_response_reconciles_from_live_queue_entry(self):
        reviews = [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]
        did, token = self.prepare_org_held(reviews=reviews, allow_queue=True)
        with patch.dict(os.environ, QUEUE_MERGE_QUEUE='1', QUEUE_DROP_RESPONSE='1'):
            with self.assertRaises(Q.QueueError):
                Q.merge(self.db, did, token, self.body)
        with Q.database(self.db) as db:
            self.assertEqual(Q.row(db, did)['state'], 'uncertain')
        with patch.dict(os.environ, QUEUE_MERGE_QUEUE='1'):
            rec = Q.reconcile(self.db, did)
        self.assertTrue(rec['merge_queued'])
        self.assertEqual(rec['state'], 'withdrawn')
        self.assertEqual(rec['receipt']['outcome'], 'merge-queued')
        self.assertEqual(rec['receipt']['queue_source'], 'unknown')
        empty_sha = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
        self.assertNotEqual(rec['receipt']['gate_sha256'], empty_sha)
        self.live.update({'merged': True, 'state': 'closed', 'merge_commit_sha': 'e' * 40})
        self.remote.write_text(json.dumps(self.live))
        merged = Q.reconcile(self.db, did)
        self.assertEqual(merged['state'], 'merged')
        self.assertEqual(merged['receipt']['gate_sha256'], rec['receipt']['gate_sha256'])
        self.assertEqual(merged['receipt']['queue_source'], 'unknown')

    def test_merge_queue_adopted_existing_and_reregister_clears_stale_receipt(self):
        reviews = [{'user': {'login': 'micosjanf'}, 'state': 'APPROVED', 'commit_id': 'a' * 40}]
        did, token = self.prepare_org_held(reviews=reviews, allow_queue=True)
        self.live['in_merge_queue'] = True
        self.remote.write_text(json.dumps(self.live))
        with patch.dict(os.environ, QUEUE_MERGE_QUEUE='1'):
            res = Q.merge(self.db, did, token, self.body)
        self.assertEqual(res['receipt']['queue_source'], 'adopted-existing')
        self.assertFalse(self.remote.with_suffix('.submissions').exists())
        rereg = Q.register(self.db, 'github.com/org/repo', 1, 'head-session', 'build-session')
        self.assertEqual(rereg['state'], 'registered')
        self.assertIsNone(rereg['receipt'])


if __name__ == '__main__':
    unittest.main()
