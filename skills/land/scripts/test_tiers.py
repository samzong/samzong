import json
import os
import subprocess
import sys
from unittest.mock import patch

from queue_fixture import Q, QueueFixture, SOURCE


class TierContracts(QueueFixture):
    def test_publication_registers_without_claiming(self):
        script = SOURCE.parents[2] / 'ship/scripts/publish-draft.py'
        if not script.is_file():
            self.skipTest('ship/scripts/publish-draft.py is not in this repository')
        result = subprocess.run([sys.executable, str(script), '--db', str(self.db), '--repo', 'samzong/repo',
                                 '--owner', 'head-session', '--executor', 'build-session', '--task-id', 'test-pub',
                                 '--title', 'test', '--body-file', str(self.proof), '--base', 'main', '--head', 'feature'],
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        item = payload['delivery']
        self.assertEqual('registered', item['state'])
        self.assertIsNone(item['token'])
        self.assertEqual('head-session', item['owner'])
        self.assertEqual('build-session', item['executor'])
        self.assertIn('diff', payload)

    @patch.dict(os.environ, QUEUE_CHECKS='[]')
    def test_no_checks_requires_personal_identity_and_current_evidence(self):
        gate = json.loads(self.ready.read_text()) | {
            'full_ci_passed': False, 'no_checks_accepted': True}
        self.ready.write_text(json.dumps(gate))
        delivery = self.delivery()
        for change in ({'authority': 'explicit-merge'}, {'full_ci_passed': True}, {'independent_review_passed': False}):
            self.ready.write_text(json.dumps(gate | change))
            with self.assertRaises(Q.QueueError):
                Q.enqueue(self.db, delivery, [], self.ready)
        self.ready.write_text(json.dumps(gate))
        token = self.claim(delivery)['token']
        with self.assertRaises(Q.QueueError):
            Q.authorize(self.db, delivery, token, self.ready)
        self.assertEqual('withdrawn', Q.handoff(self.db, delivery, token)['state'])
        delivery = self.delivery(2)
        token = self.claim(delivery)['token']
        body = self.authorize(delivery, token)
        with patch.dict(os.environ, QUEUE_CHECKS='[{"bucket":"pass"}]'), self.assertRaises(Q.QueueError):
            Q.merge(self.db, delivery, token, body)
        self.assertEqual('merged', Q.merge(self.db, delivery, token, body)['state'])

    def test_delivery_tier_survives_enqueue_and_authorization(self):
        original = json.loads(self.ready.read_text())
        for pr, (tier, proof) in enumerate((
            ('T0', {'mechanical_verified': True}),
            ('T1', {'entry_verified': True}),
            ('T2', {'entry_verified': True, 'failure_path_verified': True}),
        ), 1):
            with self.subTest(tier=tier):
                gate = original | {'review_tier': tier, **proof}
                self.ready.write_text(json.dumps(gate))
                delivery = self.delivery(pr)
                for field in (*proof, 'independent_review_passed', 'full_ci_passed', 'local_gates_passed'):
                    self.ready.write_text(json.dumps(gate | {field: False}))
                    with self.assertRaises(Q.QueueError):
                        Q.enqueue(self.db, delivery, [], self.ready)
                self.ready.write_text(json.dumps(gate))
                token = self.claim(delivery)['token']
                body = self.authorize(delivery, token)
                if tier == 'T2':
                    for bad in ({'failure_path_verified': False}, {'review_tier': 'T1'}, {'review_tier': 'T9'}):
                        self.ready.write_text(json.dumps(gate | bad))
                        with self.assertRaises(Q.QueueError):
                            self.authorize(delivery, token)
                else:
                    self.ready.write_text(json.dumps(gate | {'high_risk_surfaces': ['billing']}))
                    with self.assertRaises(Q.QueueError):
                        self.authorize(delivery, token)
                self.assertTrue(body.exists())
                Q.withdraw(self.db, delivery, token)
