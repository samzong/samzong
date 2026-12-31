import concurrent.futures
import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from queue_fixture import CLI, Q, SOURCE, QueueFixture


class QueueContracts(QueueFixture):
    def test_ready_only_handoff_releases_target(self):
        self.live['base']['repo']['html_url'] = 'https://github.com/team/repo'
        self.remote.write_text(json.dumps(self.live))
        first, second = self.delivery(1, 'github.com/team/repo'), self.delivery(2, 'github.com/team/repo')
        token = self.claim(first)['token']
        self.assertIsNone(self.claim(second))
        result = subprocess.run([sys.executable, str(SOURCE), '--db', str(self.db), 'handoff', str(first),
                                 '--token', token], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        item = json.loads(result.stdout)
        self.assertEqual('withdrawn', item['state'])
        self.assertIsNone(item['token'])
        self.assertEqual('ready-only', json.loads(item['receipt'])['outcome'])
        readback = subprocess.run([sys.executable, str(SOURCE), '--db', str(self.db), 'show', str(first)],
                                  capture_output=True, text=True)
        self.assertEqual(0, readback.returncode, readback.stderr)
        self.assertEqual(item, json.loads(readback.stdout))
        self.assertIsNotNone(self.claim(second))
        with self.assertRaises(Q.QueueError):
            Q.wait(self.db, first, 0, 1, 'build-session')
        self.assertFalse(self.remote.with_suffix('.submissions').exists())
        with self.assertRaises(Q.QueueError):
            Q.reconcile(self.db, first)
        external = json.loads(json.dumps(self.live))
        external.update(merged=True, state='closed', merge_commit_sha='c' * 40)
        with patch.object(Q, 'remote_pr', return_value=self.live):
            dependent = Q.register(self.db, 'github.com/team/repo', 3, 'head-session', 'build-session')['id']
        wrong_target = json.loads(json.dumps(external))
        wrong_target['base']['ref'] = 'release'
        self.remote.write_text(json.dumps(wrong_target))
        rejected = subprocess.run([sys.executable, str(SOURCE), '--db', str(self.db), 'reconcile', str(first)],
                                  capture_output=True, text=True)
        self.assertEqual(1, rejected.returncode, rejected.stdout + rejected.stderr)
        with Q.database(self.db) as db:
            self.assertEqual('withdrawn', Q.row(db, first)['state'])
            self.assertEqual('ready-only', json.loads(Q.row(db, first)['receipt'])['outcome'])
        with patch.object(Q, 'remote_pr', return_value=self.live), self.assertRaises(Q.QueueError):
            Q.enqueue(self.db, dependent, [first], self.ready)
        self.remote.write_text(json.dumps(external))
        reconciled = Q.reconcile(self.db, first)
        self.assertEqual('merged', reconciled['state'])
        self.assertEqual('external', reconciled['receipt']['source'])
        self.assertEqual('main', reconciled['receipt']['base'])
        self.assertEqual('c' * 40, reconciled['receipt']['merge_sha'])
        with patch.object(Q, 'remote_pr', return_value=self.live):
            Q.enqueue(self.db, dependent, [first], self.ready)
        with Q.database(self.db) as db:
            self.assertEqual('held', Q.row(db, second)['state'])
        Q.withdraw(self.db, second, self.claim(second)['token'])
        self.assertIsNotNone(self.claim(dependent))
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_external_merge_of_held_permit_releases_target(self):
        first, second = self.delivery(), self.delivery(2)
        token = self.claim(first)['token']
        self.assertEqual('queued', Q.wait(self.db, second, 0, 1, 'build-session')['state'])
        with self.assertRaises(Q.QueueError):
            Q.reconcile(self.db, first)
        external = json.loads(json.dumps(self.live))
        external.update(merged=True, state='closed', merge_commit_sha='c' * 40)
        retargeted = json.loads(json.dumps(external))
        retargeted['base']['ref'] = 'release'
        self.remote.write_text(json.dumps(retargeted))
        self.assertEqual('queued', Q.wait(self.db, second, 0, 1, 'build-session')['state'])
        self.remote.write_text(json.dumps(external))
        claimed = Q.wait(self.db, second, 0, 1, 'build-session')
        self.assertEqual('held', claimed['state'])
        with Q.database(self.db) as db:
            item = Q.row(db, first)
        self.assertEqual('merged', item['state'])
        self.assertIsNone(item['token'])
        self.assertEqual('external', json.loads(item['receipt'])['source'])
        with self.assertRaises(Q.QueueError):
            Q.withdraw(self.db, first, token)
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_controlled_merge_rejects_retargeted_result(self):
        first, second = self.delivery(), self.delivery(2)
        token = self.claim(first)['token']
        body = self.authorize(first, token)
        with patch.dict(os.environ, QUEUE_MERGED_BASE='release'):
            rejected = subprocess.run([sys.executable, str(SOURCE), '--db', str(self.db), 'merge', str(first),
                                       '--token', token, '--body-file', str(body)], capture_output=True, text=True)
        self.assertEqual(1, rejected.returncode, rejected.stdout + rejected.stderr)
        with Q.database(self.db) as db:
            item = Q.row(db, first)
            self.assertEqual('uncertain', item['state'])
            self.assertEqual(token, item['token'])
            self.assertIsNone(item['receipt'])
        with self.assertRaises(Q.QueueError):
            Q.reconcile(self.db, first)
        with patch.object(Q, 'remote_pr', return_value=self.live), self.assertRaises(Q.QueueError):
            Q.enqueue(self.db, second, [first], self.ready)
        self.assertIsNone(self.claim(second))
        self.assertEqual(1, len(self.remote.with_suffix('.submissions').read_text().splitlines()))

    def test_handoff_rejects_stale_and_inflight(self):
        first, second = self.delivery(), self.delivery(2)
        token = self.claim(first)['token']
        with self.assertRaises(Q.QueueError):
            Q.handoff(self.db, first, 'old-token')
        for change in ('draft', 'head'):
            invalid = json.loads(json.dumps(self.live))
            if change == 'draft':
                invalid['draft'] = True
            else:
                invalid['head']['sha'] = 'd' * 40
            self.remote.write_text(json.dumps(invalid))
            with self.assertRaises(Q.QueueError):
                Q.handoff(self.db, first, token)
            self.assertIsNone(self.claim(second))
        self.remote.write_text(json.dumps(self.live))
        for state in ('submitting', 'uncertain'):
            with Q.database(self.db) as db:
                db.execute('UPDATE deliveries SET state=? WHERE id=?', (state, first))
            with self.assertRaises(Q.QueueError):
                Q.handoff(self.db, first, token)
            self.assertIsNone(self.claim(second))
            with Q.database(self.db) as db:
                self.assertEqual(state, Q.row(db, first)['state'])
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_head_refresh_retains_integration_permit(self):
        delivery, successor = self.delivery(), self.delivery(2)
        old = self.claim(delivery)
        self.live['head']['sha'] = 'd' * 40
        with patch.object(Q, 'remote_pr', return_value=self.live):
            new = Q.register(self.db, 'github.com/samzong/repo', 1, 'head-session', 'build-session')
            with self.assertRaises(Q.QueueError):
                Q.register(self.db, 'github.com/samzong/repo', 1, 'head-session', 'replacement')
        self.assertEqual('held', new['state'])
        self.assertEqual(2, new['generation'])
        self.assertNotEqual(old['token'], new['token'])
        self.assertIsNone(new['gate'])
        self.assertIsNone(self.claim(successor))
        with self.assertRaises(Q.QueueError):
            Q.wait(self.db, delivery, 0, 1, 'build-session')
        self.assertEqual(new['token'], Q.wait(self.db, delivery, 0, 2, 'build-session')['token'])

    def test_wait_is_idempotent_and_generation_bound(self):
        delivery = self.delivery()
        first = Q.wait(self.db, delivery, 0, 1, 'build-session')
        second = Q.wait(self.db, delivery, 0, 1, 'build-session')
        self.assertEqual(first['token'], second['token'])
        with self.assertRaises(Q.QueueError):
            Q.wait(self.db, delivery, 0, 2, 'build-session')
        with self.assertRaises(Q.QueueError):
            Q.wait(self.db, delivery, 0, 1, 'another-build')
        program = CLI.automation(vars(Q), self.db, delivery)['command']['program']
        self.assertNotIn(first['token'], program)

    def test_unlink_during_transaction_fails_closed(self):
        delivery = self.delivery()
        with self.assertRaises(OSError):
            with Q.database(self.db) as db:
                db.execute("UPDATE deliveries SET state='withdrawn' WHERE id=?", (delivery,))
                self.db.unlink()
        with self.assertRaises(Q.QueueError):
            self.claim(delivery)

    def test_repository_identity(self):
        self.assertEqual('github.com/owner/repo', Q.canonical('git@github.com:Owner/Repo.git'))
        self.assertEqual('github.com/owner/repo', Q.canonical('https://github.com/OWNER/Repo'))

    def test_atomic_claim_and_independent_repositories(self):
        first, second = self.delivery(), self.delivery(2)
        processes = [subprocess.Popen([sys.executable, str(SOURCE), '--db', str(self.db), 'wait', str(delivery),
                     '--seconds', '0', '--generation', '1', '--executor', 'build-session'],
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for delivery in (first, second)]
        results = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=8)
            self.assertEqual(0, process.returncode, stderr)
            results.append(json.loads(stdout))
        self.assertEqual(1, sum(result['state'] == 'held' for result in results))
        third = self.delivery(3, 'github.com/owner/other')
        self.assertIsNotNone(self.claim(third))

    def test_dependencies_must_merge_before_enqueue(self):
        with patch.object(Q, 'remote_pr', return_value=self.live):
            first = Q.register(self.db, 'github.com/samzong/repo', 1, 'head-session', 'build-session')['id']
        second = self.delivery(2)
        with patch.object(Q, 'remote_pr', return_value=self.live), self.assertRaises(Q.QueueError):
            Q.enqueue(self.db, first, [second], self.ready)
        with self.assertRaises(Q.QueueError):
            self.claim(first)
        token = self.claim(second)['token']
        body = self.authorize(second, token)
        Q.merge(self.db, second, token, body)
        with patch.object(Q, 'remote_pr', return_value=self.live):
            Q.enqueue(self.db, first, [second], self.ready)
        self.assertIsNotNone(self.claim(first))

    def test_old_token_and_head_change(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        body = self.authorize(delivery, token)
        with self.assertRaises(Q.QueueError):
            Q.authorize(self.db, delivery, 'old-token', self.root / 'gate.json')
        with self.assertRaises(Q.QueueError):
            Q.merge(self.db, delivery, 'old-token', body)
        self.live['head']['sha'] = 'd' * 40
        self.remote.write_text(json.dumps(self.live))
        with self.assertRaises(Q.QueueError):
            Q.merge(self.db, delivery, token, body)
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_withdraw_after_validation_blocks_submission(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        body = self.authorize(delivery, token)
        Q.withdraw(self.db, delivery, token)
        with self.assertRaises(Q.QueueError):
            Q.merge(self.db, delivery, token, body)
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_paused_preflight_cannot_cross_revocation(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        body = self.authorize(delivery, token)
        paused, resume = threading.Event(), threading.Event()

        def remote(*args):
            paused.set()
            self.assertTrue(resume.wait(5))
            return self.live

        with patch.object(Q, 'remote_pr', side_effect=remote), concurrent.futures.ThreadPoolExecutor() as pool:
            pending = pool.submit(Q.merge, self.db, delivery, token, body)
            self.assertTrue(paused.wait(5))
            Q.withdraw(self.db, delivery, token)
            resume.set()
            with self.assertRaises(Q.QueueError):
                pending.result(timeout=8)
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_uncertain_recovery_requires_executor_proof(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        self.authorize(delivery, token)
        with Q.database(self.db) as db:
            db.execute("UPDATE deliveries SET state='uncertain' WHERE id=?", (delivery,))
        audit = self.root / 'recovery.json'
        audit.write_text(json.dumps({'executor': 'build-session', 'generation': 1, 'token': token}))
        with self.assertRaises(Q.QueueError):
            Q.recover(self.db, delivery, audit)
        with self.assertRaises(Q.QueueError):
            Q.withdraw(self.db, delivery, token)
        audit.write_text(json.dumps({'executor': 'build-session', 'generation': 1, 'token': token,
                         'old_executor_stopped': True, 'no_request_in_flight': True, 'proof': str(self.proof)}))
        self.assertEqual('withdrawn', Q.recover(self.db, delivery, audit)['state'])

    def test_duplicate_submission_and_lost_response(self):
        delivery, next_delivery = self.delivery(), self.delivery(2)
        token = self.claim(delivery)['token']
        body = self.authorize(delivery, token)
        with patch.dict(os.environ, QUEUE_DROP_RESPONSE='1', QUEUE_DROP_READ='1'):
            with concurrent.futures.ThreadPoolExecutor() as pool:
                futures = [pool.submit(Q.merge, self.db, delivery, token, body) for _ in range(2)]
                for future in futures:
                    with self.assertRaises(Q.QueueError):
                        future.result()
            self.assertIsNone(self.claim(next_delivery))
            with self.assertRaises(Q.QueueError):
                Q.reconcile(self.db, delivery)
        self.assertEqual(1, len(self.remote.with_suffix('.submissions').read_text().splitlines()))
        result = Q.reconcile(self.db, delivery)
        self.assertEqual('c' * 40, result['receipt']['merge_sha'])
        self.assertIsNotNone(self.claim(next_delivery))
        with self.assertRaises(Q.QueueError):
            Q.merge(self.db, delivery, token, body)
        self.assertEqual(1, len(self.remote.with_suffix('.submissions').read_text().splitlines()))

    def test_live_base_tip_requires_new_authorization(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        self.tip['object']['sha'] = 'd' * 40
        self.ref_file.write_text(json.dumps(self.tip))
        body = self.authorize(delivery, token, 'd' * 40)
        self.tip['object']['sha'] = 'e' * 40
        self.ref_file.write_text(json.dumps(self.tip))
        with self.assertRaises(Q.QueueError):
            Q.merge(self.db, delivery, token, body)
        self.assertFalse(self.remote.with_suffix('.submissions').exists())
        with Q.database(self.db) as db:
            item = Q.row(db, delivery)
            self.assertEqual('held', item['state'])
            self.assertEqual(token, item['token'])
            self.assertEqual('d' * 40, json.loads(item['gate'])['base_sha'])
            self.assertIsNone(item['receipt'])
        self.tip['object']['sha'] = 'd' * 40
        self.ref_file.write_text(json.dumps(self.tip))
        self.assertEqual('merged', Q.merge(self.db, delivery, token, body)['state'])

    def test_base_tip_read_failures_do_not_authorize(self):
        delivery = self.delivery()
        token = self.claim(delivery)['token']
        for failure in ('request', 'target', 'identity', 'object'):
            ref = json.loads(json.dumps(self.tip))
            remote = json.loads(json.dumps(self.live))
            if failure == 'target':
                ref['ref'] = 'refs/heads/release'
            if failure == 'identity':
                remote['base']['repo']['html_url'] = 'https://github.com/other/repo'
            if failure == 'object':
                ref['object'] = None
            self.ref_file.write_text(json.dumps(ref))
            self.remote.write_text(json.dumps(remote))
            with patch.dict(os.environ, QUEUE_REF_FAILURE='1' if failure == 'request' else ''):
                with self.assertRaises(Q.QueueError):
                    self.authorize(delivery, token)
            with Q.database(self.db) as db:
                item = Q.row(db, delivery)
                self.assertEqual('held', item['state'])
                self.assertIsNone(item['gate'])
        self.assertFalse(self.remote.with_suffix('.submissions').exists())

    def test_corrupt_missing_and_deleted_records_fail_closed(self):
        delivery = self.delivery()
        self.claim(delivery)
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.execute('DELETE FROM deliveries WHERE id=?', (delivery,))
        with self.assertRaises(Q.QueueError):
            self.claim(delivery)
        self.db.write_bytes(b'not a sqlite database')
        with self.assertRaises(sqlite3.Error):
            self.claim(delivery)
        self.db.unlink()
        with self.assertRaises(Q.QueueError):
            self.claim(delivery)
        with self.assertRaises(Q.QueueError):
            Q.initialize(self.db, self.proof)

    def test_wait_blocks_then_resumes_at_cli_entrypoint(self):
        first, second = self.delivery(), self.delivery(2)
        token = self.claim(first)['token']
        with concurrent.futures.ThreadPoolExecutor() as pool:
            waiting = pool.submit(subprocess.run, [sys.executable, str(SOURCE), '--db', str(self.db),
                                  'wait', str(second), '--seconds', '5', '--generation', '1', '--executor', 'build-session'], capture_output=True, text=True)
            time.sleep(0.25)
            self.assertFalse(waiting.done())
            Q.withdraw(self.db, first, token)
            result = waiting.result(timeout=8)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('held', json.loads(result.stdout)['state'])


if __name__ == '__main__':
    unittest.main()
