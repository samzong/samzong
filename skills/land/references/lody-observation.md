# Lody observation waiting

The land skill directory is the directory that contains `SKILL.md`. Commands call that directory `<land-skill>`.

In a Lody session with `lody_automation`, `Builder` waits for pull-request status and child `Reviewer` completion before it runs `pr-watch.sh`.
This registration replaces foreground turn blocking during active runs, not the canonical `pr-watch.sh` snapshot.
One `register` condition wakes the session once after both parallel dependencies settle, and persists across daemon restarts.
A background `run` of `pr-watch.sh` cannot wait on `session.group` and stops permanently if Lody restarts.

## Coordinate the Reviewer and registration

For a Lody `Reviewer` child session, instruct `Reviewer` to write its packet to `$XDG_STATE_HOME/liability-review/<slug>/`.
Instruct `Reviewer` to end its turn without calling `lody_session_chat`, unless an urgent blocker requires immediate action.
Routine completion messages wake `Builder` before pull-request runs finish.
After you start `Reviewer` (or after draft publication with an external reviewer), generate the wait registration with `land-queue.py` instead of copying JavaScript manually:

```bash
uv run --no-project python <land-skill>/scripts/land-queue.py \
  --db ~/.local/state/land/queue.sqlite3 observe-automation <delivery-id>
```

Pass `--no-expect-group` when no Lody `Reviewer` session runs as a child of this session.
Pass the returned `command` object directly to `lody_automation`.
Record the returned registration ID in `$XDG_STATE_HOME/land/<slug>/`.
End the turn when independent work finishes.
Do not poll GitHub or child sessions with model turns while the registration is active.

## Condition program

`observe-automation` generates this guarded `lody_automation` program with `intervalMs` set to `30000` and `expiresAt` set to thirty minutes after registration (`Date.now() + 1800000`).

```js
async ({ ctx }) => {
  try {
    const REPO = '<owner/repo>';
    const PR = '<pr-number>';
    const TARGET_HEAD = '<head-sha>';
    const REGISTERED_AT = <epoch-ms>;
    const EXPECT_GROUP = <true-or-false>;

    if (EXPECT_GROUP) {
      const { value: group } = await ctx.read('session.group');
      if (!group || group.value !== 'yes') return false;
    }

    const { value: wf } = await ctx.read('github.workflowRuns');
    if (wf && wf.status === 'observed') {
      const matching = (wf.pullRequests || []).filter((item) => item.headSha === TARGET_HEAD);
      const active = matching.some((item) => (item.runs || []).some((run) => run.status !== 'completed'));
      if (active) return false;
    }

    const prRes = await ctx.exec({
      command: 'gh',
      args: ['pr', 'view', PR, '-R', REPO, '--json', 'state,headRefOid,mergeable']
    });
    if (!prRes || prRes.exitCode !== 0) return false;
    const pr = JSON.parse(prRes.stdout);
    if (pr.state !== 'OPEN' || pr.headRefOid !== TARGET_HEAD) {
      return {
        resumeText: 'Pull request state or head changed during observation. Inspect the review packet, run pr-watch.sh once, and finish land through readiness, handoff, or merge.',
        payload: { state: pr.state, headRefOid: pr.headRefOid }
      };
    }

    const statusRes = await ctx.exec({
      command: 'gh',
      args: ['pr', 'checks', PR, '-R', REPO, '--json', 'bucket']
    });
    const rawChecks = (statusRes && statusRes.stdout ? statusRes.stdout : '').trim();
    if (rawChecks.startsWith('[')) {
      const items = JSON.parse(rawChecks);
      if (items.length === 0 && ctx.now - REGISTERED_AT < 65000) return false;
      if (items.some((item) => item.bucket === 'pending')) return false;
    } else {
      if (!statusRes || !(statusRes.stderr || '').includes('no checks reported on the ')) return false;
      if (ctx.now - REGISTERED_AT < 65000) return false;
    }

    if (pr.mergeable === 'UNKNOWN' && ctx.now - REGISTERED_AT < 120000) return false;

    return {
      resumeText: 'Observation preconditions settled. Inspect the review packet, run pr-watch.sh once, and finish land through readiness, handoff, or merge.',
      payload: { headRefOid: pr.headRefOid, mergeable: pr.mergeable }
    };
  } catch (_err) {
    return false;
  }
}
```

The `try/catch` guard returns `false` on every transient read, parse, or execution failure so five uncaught errors never move the wait to `failed`.
`gh pr checks --json bucket` exits with code `1` when checks fail, so the condition reads JSON from `stdout` first instead of discarding nonzero exits.
The sixty-five-second grace window lets new workflows register and matches repositories without workflows.

## Resume and clean up

After the registration resumes the session, inspect the `Reviewer` packet in `$XDG_STATE_HOME/liability-review/<slug>/` for the target fingerprint.
Run `bash <land-skill>/scripts/pr-watch.sh <PR>` once in the foreground to read the canonical observation JSON.
Receiving observation JSON or an `ACCEPT_LOCAL` packet is not a terminal `land` outcome: continue through readiness, immediate `handoff` if waiting on human review, or controlled `merge`.
`pr-watch.sh` still enforces bot deadlines, absent workflow registration (`exit 75`), `NO_CHECKS` rules, review threads, and mergeability.
If the registration reaches `expiresAt`, inspect it with `show` and register a new bounded wait or run `pr-watch.sh`.
Before a repair push changes the pull-request head, cancel any unfinished observation registration.
Before you end `land`, cancel active registrations.
Read back `state="cancelled"` for each registration.
Do not archive the Lody session. The Duo skill keeps the session open after acceptance.
