import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import time

from queue_evidence import digest, evidence_files, validate_evidence
from queue_github import (
    QueueError, canonical, find_merge_queue_entry, gh, live_base_tip, live_checks,
    merge_queue_receipt, merged_receipt, remote_pr, require, submit_merge_queue,
    verify_explicit_authority, verify_live_ci, verify_merge_ready,
)
from queue_sync import sync_default


VERSION = 1
SCRIPT_VERSION = hashlib.sha256(b''.join(Path(__file__).with_name(name).read_bytes() for name in ('land-queue.py', 'queue_cli.py', 'queue_github.py', 'queue_evidence.py', 'queue_sync.py'))).hexdigest()
DEFAULT_DB = Path.home() / '.local/state/land/queue.sqlite3'


def initialize(path, evidence):
    require(Path(evidence).is_file() and Path(evidence).stat().st_size > 0,
            'Initialization requires a nonempty old-executor quiescence audit.')
    path.parent.mkdir(parents=True, exist_ok=True)
    marker = path.with_suffix(path.suffix + '.identity')
    require(not path.exists() and not marker.exists(), 'State already exists. Never reinitialize recovery state.')
    identity = secrets.token_hex(32)
    with marker.open('x') as handle:
        os.chmod(marker, 0o600)
        handle.write(identity)
        handle.flush()
        os.fsync(handle.fileno())
    with path.open('xb'):
        os.chmod(path, 0o600)
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
CREATE TABLE metadata (identity TEXT NOT NULL, version INTEGER NOT NULL, audit TEXT NOT NULL, delivery_count INTEGER NOT NULL);
CREATE TABLE deliveries (
 id INTEGER PRIMARY KEY, repo TEXT NOT NULL, base TEXT NOT NULL, pr INTEGER NOT NULL,
 head TEXT NOT NULL, owner TEXT NOT NULL, executor TEXT NOT NULL, version TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('registered','queued','held','submitting','uncertain','merged','withdrawn')),
 generation INTEGER NOT NULL DEFAULT 1, token TEXT, queued_at REAL, readiness TEXT, gate TEXT, receipt TEXT,
 UNIQUE(repo,pr));
CREATE UNIQUE INDEX one_per_target ON deliveries(repo,base)
 WHERE state IN ('held','submitting','uncertain');
CREATE TABLE dependencies (delivery INTEGER NOT NULL REFERENCES deliveries(id),
 dependency INTEGER NOT NULL REFERENCES deliveries(id), PRIMARY KEY(delivery,dependency));
''')
        db.execute('INSERT INTO metadata VALUES (?,?,?,0)', (identity, VERSION, digest(evidence)))
    return {'initialized': str(path), 'version': VERSION}


@contextlib.contextmanager
def database(path):
    marker = path.with_suffix(path.suffix + '.identity')
    require(path.is_file() and marker.is_file(), 'Ledger or identity is missing. Stop and recover existing state.')
    identity_stat = path.stat()
    with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=30)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        require(db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok' and not db.execute('PRAGMA foreign_key_check').fetchall(),
                'Ledger integrity failed.')
        meta = db.execute('SELECT identity,version,delivery_count FROM metadata').fetchall()
        require(len(meta) == 1 and meta[0]['identity'] == marker.read_text() and meta[0]['version'] == VERSION,
                'Ledger identity or version does not match. Stop and recover.')
        require(meta[0]['delivery_count'] == db.execute('SELECT count(*) FROM deliveries').fetchone()[0],
                'Delivery records are missing. Stop and recover.')
        yield db
        current_stat = path.stat()
        require((current_stat.st_dev, current_stat.st_ino) == (identity_stat.st_dev, identity_stat.st_ino)
                and marker.read_text() == meta[0]['identity'], 'Ledger identity changed during the transaction. Stop and recover.')


def row(db, delivery):
    result = db.execute('SELECT * FROM deliveries WHERE id=?', (delivery,)).fetchone()
    require(result is not None, 'Delivery is missing. Stop and investigate lost state.')
    return dict(result)


def held(db, delivery, token):
    item = row(db, delivery)
    require(item['state'] == 'held' and item['token'] == token, 'Permit is not held by this token.')
    return item


def register(path, repo, pr, owner, executor):
    live = remote_pr(repo, pr)
    require(live['state'] == 'open' and not live['merged'], 'Only open PRs can register.')
    with database(path) as db:
        old = db.execute('SELECT * FROM deliveries WHERE repo=? AND pr=?', (repo, pr)).fetchone()
        values = (live['base']['ref'], live['head']['sha'], owner, executor, SCRIPT_VERSION)
        if old:
            old = dict(old)
            changed = tuple(old[k] for k in ('base', 'head', 'owner', 'executor', 'version')) != values
            require(old['state'] not in ('submitting', 'uncertain', 'merged'), 'Delivery cannot register during or after submission.')
            if changed or old['state'] == 'withdrawn':
                retaining = old['state'] == 'held'
                if retaining:
                    require((old['base'], old['owner'], old['executor']) == (values[0], owner, executor),
                            'Withdraw the current permit before changing its target, owner, or executor.')
                state = 'held' if retaining else 'registered'
                token = secrets.token_hex(32) if retaining else None
                db.execute('UPDATE deliveries SET base=?,head=?,owner=?,executor=?,version=?,state=?, '
                           'generation=generation+1,token=?,gate=NULL,readiness=NULL,queued_at=NULL,receipt=NULL WHERE id=?',
                           (*values, state, token, old['id']))
            delivery = old['id']
        else:
            delivery = db.execute('INSERT INTO deliveries(repo,pr,base,head,owner,executor,version,state) '
                                  'VALUES (?,?,?,?,?,?,?,\'registered\')', (repo, pr, *values)).lastrowid
            db.execute('UPDATE metadata SET delivery_count=delivery_count+1')
        return row(db, delivery)


def enqueue(path, delivery, dependencies, evidence):
    readiness = json.loads(Path(evidence).read_text())
    readiness['hashes'] = evidence_files(readiness)
    with database(path) as db:
        snapshot = row(db, delivery)
    live = remote_pr(snapshot['repo'], snapshot['pr'])
    verify_live_ci(snapshot, live, readiness)
    with database(path) as db:
        item = row(db, delivery)
        validate_evidence(readiness, item)
        require(item['state'] in ('registered', 'queued'), 'Only a registered or queued delivery can enqueue.')
        require(live['state'] == 'open' and not live['merged'] and live['head']['sha'] == item['head']
                and live['base']['ref'] == item['base'] and readiness.get('head') == item['head'],
                'Readiness does not cover the current open PR head and target.')
        for dependency in dependencies:
            require(dependency != delivery, 'A delivery cannot depend on itself.')
            require(row(db, dependency)['state'] == 'merged', 'Dependency is not merged. Keep this delivery registered.')
        db.execute('DELETE FROM dependencies WHERE delivery=?', (delivery,))
        db.executemany('INSERT INTO dependencies VALUES (?,?)', [(delivery, dep) for dep in dependencies])
        db.execute('UPDATE deliveries SET state=\'queued\',queued_at=COALESCE(queued_at,?),readiness=? WHERE id=?',
                   (time.time(), json.dumps(readiness, sort_keys=True), delivery))
        return row(db, delivery)


def claim(path, delivery, generation, executor):
    with database(path) as db:
        item = row(db, delivery)
        require(item['generation'] == generation and item['executor'] == executor and item['version'] == SCRIPT_VERSION,
                'Waiting executor, generation, or version is stale. Stop and inspect the delivery.')
        if item['state'] == 'held':
            require(item['token'], 'Held permit has no token. Stop and recover.')
            return item
        require(item['state'] == 'queued', 'Delivery is not queued. Stop and inspect its persistent state.')
        holder = db.execute("SELECT id FROM deliveries WHERE repo=? AND base=? AND state IN ('held','submitting','uncertain')",
                            (item['repo'], item['base'])).fetchone()
        candidate = db.execute('''SELECT d.id FROM deliveries d WHERE repo=? AND base=? AND state='queued'
 AND NOT EXISTS (SELECT 1 FROM dependencies x JOIN deliveries p ON p.id=x.dependency
 WHERE x.delivery=d.id AND p.state!='merged') ORDER BY queued_at,id LIMIT 1''', (item['repo'], item['base'])).fetchone()
        if holder or candidate is None or candidate['id'] != delivery:
            return None
        token = secrets.token_hex(32)
        db.execute("UPDATE deliveries SET state='held',token=?,gate=NULL WHERE id=? AND state='queued'", (token, delivery))
        return row(db, delivery)


def release_merged_holder(path, delivery):
    with database(path) as db:
        item = row(db, delivery)
        holder = db.execute("SELECT * FROM deliveries WHERE repo=? AND base=? AND state='held'",
                            (item['repo'], item['base'])).fetchone()
    if holder is None:
        return
    try:
        live = remote_pr(holder['repo'], holder['pr'])
    except (QueueError, subprocess.SubprocessError, OSError, ValueError, KeyError):
        return
    if live['merged'] and live['head']['sha'] == holder['head'] and live['base']['ref'] == holder['base']:
        confirmed_merge(path, holder['id'], live)


def wait(path, delivery, seconds, generation, executor):
    deadline = time.monotonic() + seconds
    probe = 0
    while True:
        result = claim(path, delivery, generation, executor)
        if result:
            return result
        if time.monotonic() >= probe:
            release_merged_holder(path, delivery)
            probe = time.monotonic() + 30
            result = claim(path, delivery, generation, executor)
            if result:
                return result
        if time.monotonic() >= deadline:
            return {'id': delivery, 'state': 'queued', 'timed_out': True}
        time.sleep(min(1, max(0, deadline - time.monotonic())))


def withdraw(path, delivery, token):
    with database(path) as db:
        item = row(db, delivery)
        require(item['state'] in ('registered', 'queued', 'held'), 'Cannot withdraw an in-flight or completed submission.')
        if item['state'] == 'held':
            require(item['token'] == token, 'A held permit requires its current token.')
        db.execute("UPDATE deliveries SET state='withdrawn',token=NULL,gate=NULL,generation=generation+1 WHERE id=?", (delivery,))
        return row(db, delivery)


def handoff(path, delivery, token):
    with database(path) as db:
        snapshot = held(db, delivery, token)
    validate_live(snapshot, remote_pr(snapshot['repo'], snapshot['pr']))
    with database(path) as db:
        item = held(db, delivery, token)
        require(item == snapshot, 'Delivery changed during handoff. Read its state before retrying.')
        receipt = {'outcome': 'ready-only', 'head': item['head'], 'executor': item['executor'], 'version': item['version']}
        db.execute("UPDATE deliveries SET state='withdrawn',token=NULL,gate=NULL,receipt=?,generation=generation+1 WHERE id=?",
                   (json.dumps(receipt, sort_keys=True), delivery))
        return row(db, delivery)


def validate_live(item, live):
    require(live['state'] == 'open' and not live['merged'] and not live['draft'], 'PR must be open and ready.')
    require(live['head']['sha'] == item['head'] and live['base']['ref'] == item['base'], 'PR head or target changed. Register and recheck evidence.')


def authorize(path, delivery, token, evidence):
    gate = json.loads(Path(evidence).read_text())
    hashes = evidence_files(gate)
    require(gate.get('authority') in ('personal-land', 'explicit-merge'), 'Missing merge authority.')
    with database(path) as db:
        snapshot = held(db, delivery, token)
    if gate['authority'] == 'explicit-merge':
        verify_explicit_authority(snapshot['repo'], snapshot['pr'], gate)
    live = remote_pr(snapshot['repo'], snapshot['pr'])
    verify_live_ci(snapshot, live, gate)
    base_tip = live_base_tip(snapshot['repo'], snapshot['base'])
    with database(path) as db:
        item = held(db, delivery, token)
        require(item['version'] == SCRIPT_VERSION, 'Executor version changed. Register again before acquiring a permit.')
        validate_live(item, live)
        validate_evidence(gate, item)
        require(gate.get('head') == item['head'] and gate.get('base_sha') == base_tip, 'Gate target does not match the live head and base.')
        gate['hashes'] = hashes
        gate['generation'] = item['generation']
        db.execute('UPDATE deliveries SET gate=? WHERE id=?', (json.dumps(gate, sort_keys=True), delivery))
        return {'id': delivery, 'authorized': True, 'head': item['head'], 'base_sha': gate['base_sha']}


def confirmed_merge(path, delivery, live):
    with database(path) as db:
        item = row(db, delivery)
        prior = json.loads(item['receipt'] or '{}')
        if item['state'] == 'merged':
            return {'id': delivery, 'state': 'merged', 'receipt': prior}
        receipt, external = merged_receipt(item, prior, live)
        db.execute("UPDATE deliveries SET state='merged',receipt=?,token=NULL WHERE id=?", (json.dumps(receipt, sort_keys=True), delivery))
    result = {'id': delivery, 'state': 'merged', 'receipt': receipt}
    if not external:
        result['local_sync'] = sync_default(item['repo'], receipt, live['base']['repo'].get('default_branch'))
    return result


def record_merge_queued(path, delivery, entry, queue_source='unknown'):
    with database(path) as db:
        item = row(db, delivery)
        require(item['state'] in ('submitting', 'uncertain'), 'Delivery is not submitting or uncertain.')
        rcpt = merge_queue_receipt(item, entry, hashlib.sha256((item['gate'] or '').encode()).hexdigest(), queue_source)
        db.execute("UPDATE deliveries SET state='withdrawn',token=NULL,gate=NULL,receipt=?,generation=generation+1 WHERE id=?",
                   (json.dumps(rcpt, sort_keys=True), delivery))
    return {'id': delivery, 'state': 'withdrawn', 'merge_queued': True, 'receipt': rcpt}


def reconcile(path, delivery):
    with database(path) as db:
        item = row(db, delivery)
        if item['state'] == 'merged':
            return item
    live = remote_pr(item['repo'], item['pr'])
    if (not live['merged'] and item['state'] in ('submitting', 'uncertain')
            and live['base']['ref'] == item['base'] and live['head']['sha'] == item['head']):
        entry = find_merge_queue_entry(item)
        if entry:
            return record_merge_queued(path, delivery, entry, 'unknown')
    return confirmed_merge(path, delivery, live)


def recover(path, delivery, evidence):
    audit = json.loads(Path(evidence).read_text())
    require(audit.get('old_executor_stopped') is True and audit.get('no_request_in_flight') is True
            and isinstance(audit.get('proof'), str) and Path(audit['proof']).is_file(),
            'Recovery requires old-executor and in-flight-request proof. OPEN alone is insufficient.')
    with database(path) as db:
        snapshot = row(db, delivery)
    live = remote_pr(snapshot['repo'], snapshot['pr'])
    with database(path) as db:
        item = row(db, delivery)
        require(item == snapshot, 'Submission changed during recovery. Reassess the audit.')
        require(item['state'] in ('submitting', 'uncertain'), 'Recovery applies only to an unresolved submission.')
        require(audit.get('executor') == item['executor'] and audit.get('generation') == item['generation']
                and audit.get('token') == item['token'], 'Recovery evidence targets another executor or generation.')
        require(not live['merged'] and live['head']['sha'] == item['head'], 'Read the merge result or changed head before recovery.')
        receipt = {'recovery_audit': digest(evidence), 'proof_sha256': digest(audit['proof']), 'prior_executor': item['executor']}
        db.execute("UPDATE deliveries SET state='withdrawn',token=NULL,gate=NULL,receipt=?,generation=generation+1 WHERE id=?",
                   (json.dumps(receipt, sort_keys=True), delivery))
        return row(db, delivery)


def merge(path, delivery, token, body):
    body_text = Path(body).read_text()
    require(body_text.strip() and body_text.rstrip().splitlines()[-1] == 'Auto-merged-by: agent',
            'Squash body must end with the agent trailer.')
    body_hash = digest(body)
    with database(path) as db:
        item = held(db, delivery, token)
    require(item['version'] == SCRIPT_VERSION and item['gate'], 'Current executor version and gate authorization are required.')
    gate = json.loads(item['gate'])
    validate_evidence(gate, item)
    require(gate['generation'] == item['generation'] and evidence_files(gate) == gate['hashes'], 'Gate evidence changed.')
    live = remote_pr(item['repo'], item['pr'])
    validate_live(item, live)
    mq = verify_merge_ready(item, live, gate)
    with database(path) as db:
        current = held(db, delivery, token)
        require(current == item and evidence_files(gate) == gate['hashes'], 'Permit or gate changed during preflight.')
        db.execute("UPDATE deliveries SET state='submitting' WHERE id=? AND state='held' AND token=?", (delivery, token))
    try:
        require(digest(body) == body_hash, 'Squash body changed before submission.')
        if mq['enabled']:
            entry, queue_source = submit_merge_queue(item, mq)
            return record_merge_queued(path, delivery, entry, queue_source)
        gh(item['repo'], 'pr', 'merge', str(item['pr']), '--squash', '--match-head-commit', item['head'], '--delete-branch', '--body-file', str(Path(body).resolve()))
        return reconcile(path, delivery)
    except (QueueError, subprocess.SubprocessError, OSError, ValueError):
        with database(path) as db:
            db.execute("UPDATE deliveries SET state='uncertain' WHERE id=? AND state='submitting'", (delivery,))
        raise


if __name__ == '__main__':
    try:
        from queue_cli import main
        main(globals())
    except (QueueError, sqlite3.Error, subprocess.SubprocessError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error), 'action': 'Stop. Preserve state and inspect the delivery.'}), file=sys.stderr)
        sys.exit(1)
