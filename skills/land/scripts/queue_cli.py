import argparse
import json
from pathlib import Path
import sys
import time


def automation(queue, path, delivery):
    with queue['database'](path) as db:
        item = queue['row'](db, delivery)
        queue['require'](item['state'] in ('queued', 'held'), 'Only a queued or held delivery can register a wait.')
    args = [str(Path(__file__).with_name('land-queue.py').resolve()), '--db', str(path), 'wait', str(delivery), '--seconds', '0',
            '--generation', str(item['generation']), '--executor', item['executor']]
    command = json.dumps({'command': sys.executable, 'args': args})
    message = json.dumps(f'Land permit continuation: delivery {delivery}, generation {item["generation"]}. '
                         'Run show in the recorded worktree. Continue only if this generation and executor still hold the permit. '
                         'Resume the authorized task, not a bare merge.')
    failure = json.dumps(f'Land queue requires recovery: delivery {delivery}. Read show and the failed condition. '
                         'Do not merge or release an uncertain permit.')
    program = ('async ({ ctx }) => { const r = await ctx.exec(' + command + '); '
               'if (r.exitCode !== 0) return {resumeText: ' + failure + '}; '
               'const d = JSON.parse(r.stdout); '
               'if (d.state === "held") return {resumeText: ' + message + '}; '
               'if (d.state === "queued" && d.timed_out === true) return false; '
               'return {resumeText: ' + failure + '}; }')
    return {'command': {'type': 'register', 'reason': f'Wait for land delivery {delivery}',
                        'intervalMs': 30000, 'program': program}}


def observe_automation(queue, path, delivery, expect_group=True, expires_ms=1800000):
    queue['require'](expires_ms > 0, 'expiresMs must be positive.')
    with queue['database'](path) as db:
        item = queue['row'](db, delivery)
        queue['require'](item['state'] not in ('merged',), 'Cannot observe an already merged delivery.')
    registered_at = int(time.time() * 1000)
    repo = json.dumps(item['repo'])
    pr = json.dumps(str(item['pr']))
    target_head = json.dumps(item['head'])
    expect = 'true' if expect_group else 'false'
    program = (
        'async ({ ctx }) => { try { '
        f'const REPO = {repo}; const PR = {pr}; const TARGET_HEAD = {target_head}; '
        f'const REGISTERED_AT = {registered_at}; const EXPECT_GROUP = {expect}; '
        'if (EXPECT_GROUP) { const { value: group } = await ctx.read("session.group"); if (!group || group.value !== "yes") return false; } '
        'const { value: wf } = await ctx.read("github.workflowRuns"); '
        'if (wf && wf.status === "observed") { '
        'const matching = (wf.pullRequests || []).filter((item) => item.headSha === TARGET_HEAD); '
        'if (matching.some((item) => (item.runs || []).some((run) => run.status !== "completed"))) return false; } '
        'const prRes = await ctx.exec({ command: "gh", args: ["pr", "view", PR, "-R", REPO, "--json", "state,headRefOid,mergeable"] }); '
        'if (!prRes || prRes.exitCode !== 0) return false; '
        'const pr = JSON.parse(prRes.stdout); '
        'if (pr.state !== "OPEN" || pr.headRefOid !== TARGET_HEAD) return { '
        'resumeText: "Pull request state or head changed during observation. Inspect the review packet, run pr-watch.sh once, and finish land through readiness, handoff, or merge.", '
        'payload: { state: pr.state, headRefOid: pr.headRefOid } }; '
        'const statusRes = await ctx.exec({ command: "gh", args: ["pr", "checks", PR, "-R", REPO, "--json", "bucket"] }); '
        'const rawChecks = (statusRes && statusRes.stdout ? statusRes.stdout : "").trim(); '
        'if (rawChecks.startsWith("[")) { '
        'const items = JSON.parse(rawChecks); '
        'if (items.length === 0 && ctx.now - REGISTERED_AT < 65000) return false; '
        'if (items.some((item) => item.bucket === "pending")) return false; '
        '} else { '
        'if (!statusRes || !(statusRes.stderr || "").includes("no checks reported on the ")) return false; '
        'if (ctx.now - REGISTERED_AT < 65000) return false; } '
        'if (pr.mergeable === "UNKNOWN" && ctx.now - REGISTERED_AT < 120000) return false; '
        'return { resumeText: "Observation preconditions settled. Inspect the review packet, run pr-watch.sh once, and finish land through readiness, handoff, or merge.", '
        'payload: { headRefOid: pr.headRefOid, mergeable: pr.mergeable } }; '
        '} catch (_err) { return false; } }'
    )
    return {'command': {'type': 'register', 'reason': f'Observe PR {item["pr"]} and child Reviewer',
                        'intervalMs': 30000, 'expiresAt': registered_at + expires_ms, 'program': program}}


def approval_automation(queue, path, delivery, reviewers=None, expires_ms=7200000):
    queue['require'](expires_ms > 0, 'expiresMs must be positive.')
    with queue['database'](path) as db:
        item = queue['row'](db, delivery)
        prior = json.loads(item['receipt'] or '{}')
        queue['require'](item['state'] == 'withdrawn' and prior.get('outcome') == 'ready-only',
                         'Approval wait requires a ready-only handoff delivery.')
    registered_at = int(time.time() * 1000)
    repo = json.dumps(item['repo'])
    pr = json.dumps(str(item['pr']))
    target_head = json.dumps(item['head'])
    req_reviewers = json.dumps([r.strip().lower() for r in (reviewers or []) if r and r.strip()])
    program = (
        'async ({ ctx }) => { try { '
        f'const REPO = {repo}; const PR = {pr}; const TARGET_HEAD = {target_head}; '
        f'const REQUIRED_REVIEWERS = {req_reviewers}; '
        'const prRes = await ctx.exec({ command: "gh", args: ["pr", "view", PR, "-R", REPO, "--json", "state,headRefOid,isDraft,mergeStateStatus,reviews,statusCheckRollup"] }); '
        'if (!prRes || prRes.exitCode !== 0) return false; '
        'const pr = JSON.parse(prRes.stdout); '
        'if (pr.state !== "OPEN" || pr.headRefOid !== TARGET_HEAD || pr.isDraft) return { '
        'resumeText: "PR state, head, or draft status changed during review wait. Reconcile or inspect before re-registering.", '
        'payload: { state: pr.state, headRefOid: pr.headRefOid, isDraft: pr.isDraft } }; '
        'const checks = Array.isArray(pr.statusCheckRollup) ? pr.statusCheckRollup : []; '
        'const pending = checks.some((c) => c.status !== undefined ? c.status !== "COMPLETED" : ["PENDING", "EXPECTED"].includes(c.state || "")); '
        'const failed = checks.some((c) => c.status !== undefined ? (c.status === "COMPLETED" && !["SUCCESS", "SKIPPED", "NEUTRAL", ""].includes(c.conclusion || "")) : ["FAILURE", "ERROR"].includes(c.state || "")); '
        'if (failed) return { resumeText: "CI failed during approval wait. Inspect checks and repair before re-registering.", payload: { headRefOid: pr.headRefOid } }; '
        'const latest = {}; '
        'for (const r of (pr.reviews || [])) { '
        'if (!["APPROVED", "CHANGES_REQUESTED", "DISMISSED"].includes(r.state)) continue; '
        'const login = (r.author && r.author.login ? r.author.login : "").trim().toLowerCase(); '
        'if (login) latest[login] = r; } '
        'if (Object.values(latest).some((r) => r.state === "CHANGES_REQUESTED")) return { '
        'resumeText: "Reviewer requested changes during approval wait. Assess feedback and repair.", payload: { headRefOid: pr.headRefOid } }; '
        'const approvedOnHead = new Set(Object.entries(latest).filter(([, r]) => r.state === "APPROVED" && r.commit && r.commit.oid === TARGET_HEAD).map(([k]) => k)); '
        'const approvalOk = REQUIRED_REVIEWERS.length > 0 ? REQUIRED_REVIEWERS.every((u) => approvedOnHead.has(u)) : approvedOnHead.size > 0; '
        'if (!pending && approvalOk && pr.mergeStateStatus === "CLEAN") return { '
        'resumeText: "Approval and CLEAN status verified on current head. Re-register, enqueue, claim, authorize explicit-merge, and merge.", '
        'payload: { headRefOid: pr.headRefOid, mergeStateStatus: pr.mergeStateStatus } }; '
        'return false; '
        '} catch (_err) { return false; } }'
    )
    return {'command': {'type': 'register', 'reason': f'Wait for human approval on PR {item["pr"]}',
                        'intervalMs': 45000, 'expiresAt': registered_at + expires_ms, 'program': program}}


def main(queue):
    parser = argparse.ArgumentParser(description='Coordinate participating land executors on one machine.')
    parser.add_argument('--db', type=Path, default=queue['DEFAULT_DB'])
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init').add_argument('--quiescence-evidence', required=True)
    reg = sub.add_parser('register')
    reg.add_argument('--repo', required=True)
    reg.add_argument('--pr', type=int, required=True)
    reg.add_argument('--owner', required=True)
    reg.add_argument('--executor', required=True)
    for name in ('show', 'enqueue', 'wait', 'withdraw', 'handoff', 'authorize', 'merge', 'reconcile', 'recover', 'automation', 'observe-automation', 'approval-automation'):
        cmd = sub.add_parser(name)
        cmd.add_argument('delivery', type=int)
        if name in ('withdraw', 'handoff', 'authorize', 'merge'):
            cmd.add_argument('--token', required=name != 'withdraw')
        if name == 'enqueue':
            cmd.add_argument('--depends-on', type=int, action='append', default=[])
            cmd.add_argument('--readiness-evidence', required=True)
        if name == 'wait':
            cmd.add_argument('--seconds', type=int, default=540)
            cmd.add_argument('--generation', type=int, required=True)
            cmd.add_argument('--executor', required=True)
        if name in ('authorize', 'recover'):
            cmd.add_argument('--evidence', required=True)
        if name == 'merge':
            cmd.add_argument('--body-file', required=True)
        if name == 'observe-automation':
            cmd.add_argument('--no-expect-group', action='store_true')
            cmd.add_argument('--expires-ms', type=int, default=1800000)
        if name == 'approval-automation':
            cmd.add_argument('--reviewer', action='append', default=[])
            cmd.add_argument('--expires-ms', type=int, default=7200000)
    args = parser.parse_args()
    path = args.db.expanduser().resolve()
    if args.command == 'init':
        result = queue['initialize'](path, args.quiescence_evidence)
    elif args.command == 'register':
        queue['require'](args.owner.strip() and args.executor.strip() and args.pr > 0, 'Owner, executor, and positive PR number are required.')
        result = queue['register'](path, queue['canonical'](args.repo), args.pr, args.owner, args.executor)
    elif args.command == 'enqueue':
        result = queue['enqueue'](path, args.delivery, args.depends_on, args.readiness_evidence)
    elif args.command == 'wait':
        queue['require'](0 <= args.seconds <= 540, 'Foreground wait must be between 0 and 540 seconds.')
        result = queue['wait'](path, args.delivery, args.seconds, args.generation, args.executor)
    elif args.command == 'withdraw':
        result = queue['withdraw'](path, args.delivery, args.token)
    elif args.command == 'handoff':
        result = queue['handoff'](path, args.delivery, args.token)
    elif args.command == 'authorize':
        result = queue['authorize'](path, args.delivery, args.token, args.evidence)
    elif args.command == 'merge':
        result = queue['merge'](path, args.delivery, args.token, args.body_file)
    elif args.command == 'reconcile':
        result = queue['reconcile'](path, args.delivery)
    elif args.command == 'recover':
        result = queue['recover'](path, args.delivery, args.evidence)
    elif args.command == 'automation':
        result = automation(queue, path, args.delivery)
    elif args.command == 'observe-automation':
        result = observe_automation(queue, path, args.delivery, expect_group=not args.no_expect_group, expires_ms=args.expires_ms)
    elif args.command == 'approval-automation':
        result = approval_automation(queue, path, args.delivery, reviewers=args.reviewer, expires_ms=args.expires_ms)
    else:
        with queue['database'](path) as db:
            result = queue['row'](db, args.delivery)
    print(json.dumps(result, sort_keys=True))
