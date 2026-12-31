# Integration permit queue

The machine ledger coordinates participating land executors, not remote GitHub writers.
It does not grant merge authority or lock the remote base branch.
Use one SQLite database at `~/.local/state/land/queue.sqlite3` across repositories and worktrees.
An explicit `--db` selects isolated state for probes, never a second production ledger.

## Design contract

Use Python's standard library, SQLite transactions, and the existing `gh` executable.
A file lock alone is simpler, but cannot retain uncertain remote submissions or delivery identity after a process exits.
The ledger is authoritative coordination data, not a rebuildable cache.
Ordinary commands must open existing state, reject missing identity or database files, and run integrity checks.
Initialization is explicit and requires evidence that old executors have no merge request in flight.
Never initialize missing state as recovery.

A delivery is unique by canonical GitHub host, repository, and PR number.
The same row retains its owner, executor, implementation version, head, base branch, state, token, and merge receipt.
Canonical repository identity comes from GitHub, not a checkout path or a product group.
Draft registration does not reserve a permit.
Only a delivery with completed readiness evidence and satisfied dependencies enters the FIFO queue for its repository and target branch.
Different repository and target-branch pairs can run concurrently.

The merge path is `registered -> queued -> held -> submitting -> merged`.
A completed ready-only handoff follows `held -> withdrawn` with a `ready-only` receipt.
After readiness checks, cancel the recorded wait automation before handoff. Read back its cancellation and the withdrawn delivery.
The PR stays ready. After a human decision, the executor needs fresh registration and a new permit.
A withdrawn delivery can register again with a new generation.
A changed PR head or implementation version invalidates the token and gate evidence.
If the same executor already holds the permit, registration retains that permit with a new generation and token.
This lets the executor integrate necessary changes without opening the protected path to a successor.
Before changing a held permit's target, owner, or executor, withdraw it after the no-in-flight check, then register again.
A submitting or uncertain delivery cannot withdraw, transfer, or register a replacement.
No time-to-live expires a permit.
A held permit ends without its executor only when GitHub confirms that its PR merged at the registered head and target.
A held delivery has sent no request through this ledger, so that merge leaves nothing in flight.
While blocked by such a holder, `wait` reads its PR at most every 30 seconds and records an external merge receipt.
Anyone can run `reconcile` on the holder for the same result. An unmerged, retargeted, or unreadable holder PR keeps the permit.
A missing response, crash, or open PR after submission does not prove that a remote request stopped.
After a submission, retain the permit until GitHub confirms merge, or recovery proves that no request remains in flight.
Recovery also requires proof that the old executor stopped. Neither `handoff` nor `withdraw` releases a submitting or uncertain delivery.

## Command contract

The land skill directory is the directory that contains `SKILL.md`. Commands call that directory `<land-skill>`.

Run `uv run --no-project python <land-skill>/scripts/land-queue.py --help` for exact arguments.
All commands return JSON. A nonzero exit is not a successful transition.
The stable operations are:

- `init`: Create a new ledger after an explicit quiescence audit.
- `register`: Read the remote PR and create or refresh its delivery row after draft publication or reuse.
- `enqueue`: Record readiness and dependency delivery IDs without claiming merge authority.
- `wait`: Block in the foreground and atomically claim the oldest eligible delivery, or return bounded timeout.
- `show`: Read durable delivery state and receipts across turns.
- `withdraw`: Retire a registered, queued, or held delivery. Reject an in-flight submission.
- `handoff`: Confirm an open ready PR at the registered head, record a ready-only receipt, and withdraw its held permit.
- `authorize`: Bind gate evidence and merge authority to the held token, exact PR head, and assessed base SHA.
- `merge`: Recheck the token, remote identity, head, base, readiness, and gate evidence inside the controlled submission path.
- `reconcile`: Confirm a submitted merge, or an external merge of a `registered`, `queued`, `held`, or `ready-only` `withdrawn` delivery, at the registered head and target.
- `recover`: Withdraw an unresolved submission only after an audited executor stop and proof that no request remains in flight.
- `automation`: Print a `lody_automation` registration that waits for a queued permit to reach `held`.
- `observe-automation`: Print a guarded `lody_automation` registration that waits for child `Reviewer` completion and CI settlement before `pr-watch.sh`.
- `approval-automation`: Print a guarded `lody_automation` registration after `ready-only` `handoff` that waits for current-head `APPROVED` and `CLEAN` state.

The merge command persists `submitting` before it calls `gh pr merge`.
Repeated calls cannot submit concurrently, even with the same token.
The command owns the request and the result readback. Never validate a token and then run a bare merge command.
A failed or missing readback retains an uncertain permit and blocks that target branch.
Before recording a merge, require the actual head and target branch to match the registered delivery.
A merge into another branch cannot satisfy this delivery or its dependents. Retain any submitting or uncertain reservation.
The successful receipt includes the head, confirmed target branch, merge SHA, executor, implementation version, and gate evidence digest.

## Local sync

Read `local_sync` from the first controlled merge confirmation, including recovery through `reconcile`. Report the checkout result separately from the remote merge.
The queue fast-forwards a clean checkout of the default branch that tracks `origin`. It leaves a matching tip alone.
For a divergence, it requires the exact PR head and reproduces the squash tree against the merge parent before creating a backup branch.
Report the backup name and any skip or failure. If sync fails, inspect the default checkout and report its actual branch and HEAD.
Never resubmit the merge or force a reset to fix local sync. Replaying an existing receipt does not repeat the sync.

## Evidence and host limits

Acquire the permit before the final fetch, impact assessment, integration, verification, review delta, final gate, and merge.
Do not chase the default branch while queued.
After acquisition, assess all accumulated base changes once.
Reuse unaffected evidence. Integrate or repeat verification only for affected behavior or an explicit repository gate.
If the base changes after authorization, reassess impact and authorize the new base. Do not silently reuse the old authorization.
Use the current commit of the registered target branch for `base_sha`, not PR `base.sha` or GraphQL `baseRefOid`.
Those PR fields can retain an older associated OID while the branch advances.
Authorization and final submission read the exact Git reference for the canonical repository and registered branch.
A failed read, different reference, or missing commit rejects the action. There is no fallback to PR metadata.
The final ref read occurs outside the SQLite transaction, immediately before the local submission transition.
The controlled command uses a server-side head guard, not a base-tip guard. An external writer can still advance the base after that read.
The permit serializes participating executors; it is not a server-side base lock.

Gate evidence records the reviewed head, assessed base SHA, independent packet, CI result, local gates, blocker disposition, and merge authority.
Use one evidence file across both transitions. Record the [review tier](../../liability-review/SKILL.md#triage) and actual observations in local evidence. The flags attest that evidence and never replace it. Prior files without a tier require reassessment before use. Re-register active deliveries after an executor version change. No database conversion is required.

| review_tier | Required additional true fields |
|---|---|
| T0 | mechanical_verified |
| T1 | entry_verified |
| T2 | entry_verified, failure_path_verified |

A declared high-risk surface requires T2. The tier cannot decrease within a registered generation. Every tier requires independent review, local and CI gates, resolved blockers and the same authority. At authorization reassess the current base, refresh only affected proof and recheck the live head. Never carry a previous merge authorization forward.

Use this T1 example for `enqueue --readiness-evidence` and `authorize --evidence`. For Ready without a merge, omit `authority` at enqueue.

```json
{
  "head": "<exact PR head SHA>",
  "review_tier": "T1",
  "entry_verified": true,
  "base_sha": "<assessed live base SHA>",
  "independent_packet": "<absolute path to the verified packet>",
  "local_evidence": "<absolute path to local verification evidence>",
  "authority_evidence": "<absolute path to the applicable authorization evidence>",
  "local_gates_passed": true,
  "full_ci_passed": true,
  "independent_review_passed": true,
  "blockers_resolved": true,
  "authority": "personal-land"
}
```

For GitHub queue entry, record separate permission in `authority_evidence` as `merge_queue_authorized: true`. Include `repo`, the PR number in `prs`, and the owner’s instruction in `user_authorization`.

Use `explicit-merge` only with explicit authorization for the repository and target PR.
Its `authority_evidence` JSON file must specify `"repo"`, a nonempty `"user_authorization"`, either `"prs"` containing the PR number or a nonempty `"wave_scope"`, and optional `"required_reviewers"` and `"approval_required"` fields.
For `explicit-merge`, `gate.json` must explicitly declare `high_risk_surfaces`, even when there are none.
Use `[]` or `false` only after checking the diff and affected callers for all five surfaces.
A list accepts only `migration_schema`, `auth`, `billing`, `public_api_contract`, and `live_entrypoint` (case and outer whitespace are normalized).
A nonempty list or `true` requires `runtime_probe` evidence from the real affected entrypoint.
Explicit-merge approval eligibility adds no separate total line-count cap beyond the `pre-ship` 400-line default diff limit (with explicit owner authorization bound to the change), anti-golfing review, and the `<= 4` PR task cap.

A text `runtime_probe` must contain a nonempty observed probe description.
A structured probe must contain at least one non-status string with actual measured content.
If present, each `verdict`, `status`, or `result` value must be a string equal to `passed`, `pass`, `verified`, or `ok`.
Status field names and values ignore case and outer whitespace.
Empty objects and status-only objects do not count as evidence.
Strings are trimmed, lowercased for validation, and stripped of outer periods (`.` or `。`).
Reject placeholders: `unverified`, `none`, `null`, `n/a`, `na`, `todo`, `tbd`, `pending`, `skipped`, `false`, `unknown`, `未验证`, `待验证`, `无`, and `跳过`.
Also reject strings starting with `unverified:`, `unverified `, or `未验证`.
Other types are invalid. For example:

```json
{
  "authority": "explicit-merge",
  "high_risk_surfaces": ["auth", "live_entrypoint"],
  "runtime_probe": {
    "status": "passed",
    "entrypoint": "POST /login, then GET /session on the isolated candidate server",
    "observed": "Login returned 200; the session returned the expected user id; invalid credentials returned 401."
  }
}
```

These fields extend the full gate object above; they do not replace its other evidence.
A valid text alternative is `"runtime_probe": "POST /login returned 200; GET /session returned the expected user id."`.
The executor must inspect the probe output and bind it to the candidate head; parsing a string cannot prove execution.
Keep commands, observed output, target identity, and source evidence in the local gate evidence.
Never include secrets.

Check these fields before registering `approval-automation`.
If evidence is missing or unverified, run `handoff` immediately after the first `gh pr ready` and stop at Ready + handoff for human review.
Both `authorize` and the `merge` preflight enforce this declaration and probe shape after the existing authority assertions.
If post-approval `authorize` rejects, run `handoff` immediately to release the held permit.
A rejected `merge` preflight stays `held`, without entering `submitting` or `uncertain`; hand it off when stopping.

Before `merge` enters `submitting` for `explicit-merge`, it makes sure that `mergeable === true`, `mergeable_state === "clean"`, no reviewer has a latest actionable state of `CHANGES_REQUESTED`, and an `APPROVED` review with `commit_id === head` exists from all `required_reviewers` (or any reviewer unless `"approval_required": false`).
Failed preflight conditions reject the call while keeping the permit `held`, so deterministic GitHub rejections never lock the target branch in `uncertain`.
For [verified `NO_CHECKS`](../SKILL.md#ownership-and-final-checks), set `full_ci_passed: false` and `no_checks_accepted: true`. The queue verifies personal ownership even without merge authority.
For passing CI, set `full_ci_passed: true` and omit `no_checks_accepted`.
Evidence paths must exist. The ledger binds their SHA-256 digests to the head, assessed base, and permit generation.
The executor must first inspect those files and satisfy the independent-packet contract. A true Boolean is not that inspection.
If evidence changes, authorize again after inspecting the change.
`recover --evidence` takes JSON with `executor`, `generation`, `token`, `old_executor_stopped`, `no_request_in_flight`, and `proof`.
The two proof claims must be true. `proof` is an absolute path to Head's inspected recovery audit.
Do not use a current OPEN state as the recovery proof.

The ledger records a participating executor's attestation. It cannot prove a model's judgment or stop a privileged manual GitHub writer.
Retain source evidence in `$XDG_STATE_HOME/land/<slug>/` (default `~/.local/state/land/<slug>/`). Do not put secrets or runtime state in Git.

Foreground waiting performs no model calls.
A host tool deadline ends that wait, not the durable queue entry.
Do not repeat bounded waits through periodic model turns.
For durable Lody waiting, use the native host integration below.
If another host cannot resume automatically, preserve the delivery ID and report that limitation.
Do not invent background shell wakeups, periodic model queries, a resident coordinator model, or a cross-machine service.
Before production activation, audit older executors and pending turns. A changed skill does not stop them.

## Use reviewed code before installation

For a repair PR, use its reviewed worktree's publisher and queue script against the existing default ledger.
Use the same queue core, CLI, and GitHub adapter for registration, waiting, authorization, and merge.
Their contents define the recorded implementation version.
Do not initialize a second ledger or use an older script to avoid a new check.
Before yielding to a repair, the holder must make sure that no submission is in flight.
Then withdraw and read back the result.
Only its executor performs that withdrawal. A report or OPEN snapshot is not the release.
When resuming a withdrawn delivery, register it with the new code, rebuild its evidence, and acquire a fresh generation and token.
Do not reuse its old gate, token, or associated PR base OID. Keep historical merged receipts unchanged.

## Native Lody waiting

Read the running host's `lody_automation` help and its `lody-automations` skill before registration.
After enqueue, run `automation <delivery-id>` with the same queue script and database.
Pass the returned `command` to `lody_automation`. Record the returned automation ID in `$XDG_STATE_HOME/land/<slug>/`.
Then end the current turn when independent work is complete.
The daemon checks the condition with ordinary `ctx.exec` processes. It makes no model calls while the delivery remains queued.
The program runs `wait` with zero seconds, the exact generation, and the registered executor.
An already-held permit returns the same token. Interrupted or repeated checks do not rotate tokens or submit merges.
The program does not put the token in continuation text.
It returns false only for a valid queued state. Errors or unexpected states request a recovery turn instead of silent retries.

On a match, Lody queues a new turn in the original Session under its existing permissions.
At that turn, run `show` and compare the delivery, generation, executor, implementation version, and held state before continuing.
A delayed notification does not authorize a different delivery or head.
On withdrawal, cancel the recorded automation and inspect the delivery before withdrawal.
Cancellation does not undo a completed claim. A held permit still requires its current token to withdraw.
The daemon persists registrations across its own restart, but it must run to check and deliver them.
Offline machines and sleeping hosts delay progress. User Stop and archival retain their existing restrictions.
Do not set a time-to-live that expires the permit or automatically transfers it.

The ledger detects missing files, mismatched instance identities, malformed state, and missing delivery rows.
It rechecks the database file identity before committing a transaction.
It cannot prevent a same-user process from deleting or replacing state concurrently with an external request.
It does not defend against malicious modification by the local operating-system user.
Treat deletion during an in-flight request as unresolved state loss. Audit the old executor and GitHub before recovery.
