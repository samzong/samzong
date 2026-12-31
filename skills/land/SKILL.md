---
name: land
description: >
  Observe CI and review after ship creates a draft PR. Repair confirmed blockers
  in the original development session, mark green PRs ready in every repository,
  then squash merge eligible personal PRs.
---

# Land

Run after `ship` creates or reuses the task PR. Both explicit `$ship` and delivery-loop draft mode create draft PRs.
`land` owns readiness and merge decisions. An owner instruction to stop at draft, prohibit pushing, or prohibit merging still applies.
The responsible `Builder` (or single-agent development session) runs `land` in the original development session. In multi-target batches, the host accepts the final state against the table below.

The land skill directory is the directory that contains this file. Commands below call that directory `<land-skill>`.

## Observe

Run the script from the task repository. It requires `gh`, `jq`, and GNU `timeout` (`brew install coreutils` on macOS).

```bash
bash <land-skill>/scripts/pr-watch.sh <PR number or URL>
```

During development of this skill, run the script from the reviewed worktree.
Observe in draft for every repository. CI and independent review run in parallel after draft publication; neither can substitute for the other. For green results, mark the PR ready after observation and Ownership and final checks.
When checks exist, the script uses `gh pr checks --watch` to block until they finish. Do not poll CI with model turns.
In Lody sessions with `lody_automation`, follow [Lody observation waiting](references/lody-observation.md) before you run `pr-watch.sh`.
Wait in one registration for child `Reviewer` completion and finished pull-request runs.
After that registration resumes the session, inspect the review packet and run `pr-watch.sh` once.
If checks are absent but recent merged PRs have checks, wait up to five minutes for registration, at thirty-second intervals.
If registration times out, the script exits 75. Run observation again rather than treating this as `NO_CHECKS`.
If the five recent merged PRs also have no checks, wait sixty seconds and read again before accepting `NO_CHECKS`.
If that read still has no checks, skip the watch and read checks again with the final PR state.
If an executed watch fails, require a failed or cancelled check in the final read. An empty list does not explain the failure.
After the watch, it reads checks, reviews, issue comments, unresolved review threads, mergeability, and draft state.
It finds bot reviewers on the five most recently merged PRs. It waits only for bots without any review on this PR.
An existing bot review on an older head counts as a review. Do not wait for that bot again after a repair push.
The bots share one ten-minute deadline. At that deadline, the script treats missing bot reviews as quiet and sets `botTimedOut: true`.

One run takes at most thirty minutes, plus process termination time. The checks watch has a twenty-minute limit.
Each other `gh` command has a sixty-second limit within the remaining time.
On timeout, pending checks, unknown mergeability, or head changes, run the script again. Do not infer success from an error.
Authentication and API errors stop observation. They do not produce a quiet result.

The script writes one JSON object to stdout. Progress and errors go to stderr.
The object includes `conclusion`, `headSha`, `checks`, feedback summaries, `mergeable`, `mergeStateStatus`, `isDraft`, and `botTimedOut`.
Feedback includes stable IDs and source URLs. A merged PR supports read-only verification. Never mutate an already merged or closed PR.

## Repair

**Repair round budget**: Follow the unified budget in
`liability-review/SKILL.md#repair-round-budget`. The initial review is `h0`;
at most three repair rounds (`h1`, `h2`, `h3`) are allowed for the same
logical change. After `h3`, if blocking findings remain, stop automatic repair
and enter diagnosis using `systematic-debugging`'s Diagnosis Exit Gate.
Changing reviewer, session, Skill, or base ref does not reset the budget.

Each round contains a confirmed correction, its verification, a push, and another observation.
The responsible `Builder` (or single-agent development session) owns corrections and integration. Reuse the original development session and valid verification evidence.
Apply the committed pre-push gate with draft-publication purpose. Before a repair push, read the live draft state. For a ready PR, require a verified independent packet and the CI gate for the proposed target. If one or both are missing, run `gh pr ready <PR> -R <owner/repo> --undo`. Read back `isDraft=true` before pushing. Before readiness, require repository gates and the final-target independent review packet for the resulting target. Default-branch-only reintegration uses the packet contract's merge-resolution delta and focused local checks; CI runs the full gates.

| Conclusion | Action |
| --- | --- |
| `CI_FAILED` | Use `systematic-debugging` to identify and fix the cause. Verify, push, and observe again. |
| `HAS_COMMENTS` | Apply `pr-eval` assessment logic to each opinion. Fix only confirmed blockers. Verify, push, and observe again. |
| `CONFLICT` | Stop in draft and report the conflict in the harvest packet. |
| `GREEN_QUIET` | Continue to ownership and final checks. |
| `NO_CHECKS` | Continue to ownership and final checks. |

For feedback, retain each ID, assessed head, disposition, and evidence in `$XDG_STATE_HOME/land/<slug>/` (default `~/.local/state/land/<slug>/`).
Old comments remain in GitHub after a correction. Do not count their presence as a new blocker automatically.
For `HAS_COMMENTS` with no remaining confirmed blocker, use the observed checks to determine `GREEN_QUIET` or `NO_CHECKS` eligibility.
Reassess changed feedback and corrections. Do not add replies, resolve threads, or post comments without separate authority.
Required human approval or an unresolved human thread never keeps a green PR in draft.
If policy blocks a green personal PR from merging, keep it ready and report the merge blocker.
After three repair rounds without an eligible result, stop in draft and return the remaining blockers.
When an outcome requires draft and the open PR is ready, run `gh pr ready <PR> -R <owner/repo> --undo`.

## Acquire the integration permit

Use the machine ledger described in [Integration permit queue](references/integration-queue.md).
Run `uv run --no-project python <land-skill>/scripts/land-queue.py --help` for command arguments.
Use the delivery ID returned by draft publication. Keep the same row through repairs and later turns.
If an older publication has no delivery ID, use `register` after the remote PR readback.
Registration reserves no permit and grants no merge authority.
Before first activation, audit older executors and queued turns. Record proof that no old merge request remains in flight.
Only then run `init --quiescence-evidence <audit-file>` against the default machine ledger.
Never run init to replace lost state. Missing, corrupt, or uncertain state stops the affected transition.

Before `enqueue`, apply [the CI gate](#ownership-and-final-checks) to the current head. Require local gates, independent review and no blockers.
Supply `--readiness-evidence <json-file>` and one `--depends-on <delivery-id>` for each required predecessor.
Predecessors must have confirmed merge receipts before enqueue succeeds.
Carry the [delivery tier and verification](../_shared/delivery.md) into the [queue evidence](references/integration-queue.md#evidence-and-host-limits). This records eligibility, not permission to merge.
For Lody, follow [Native Lody waiting](references/integration-queue.md#native-lody-waiting).
Run `automation <delivery-id>` and pass its returned command to the native `lody_automation` tool.
Record the automation ID, then end the turn. The daemon runs ordinary processes without model calls while the permit is unavailable.
A matched condition queues a new turn in this Session. It does not revive an expired active turn.
For bounded foreground use, run `wait <delivery-id> --generation <generation> --executor <executor> --seconds 540`.
A timeout preserves the queued row. Do not loop through model turns or chase the base while queued.
If the host cannot continue automatically, report that limitation instead of inventing a shell wakeup.

After `wait` returns `state=held`, retain its token for the final integration path.
The permit covers final fetch, impact assessment, necessary integration, verification, review delta, gates, readiness, merge, and result readback.
Fetch once and assess accumulated changes. Reuse unaffected evidence instead of mechanically reintegrating every base advance.
Record the registered branch's current Git ref tip in `base_sha`, not PR `base.sha` or `baseRefOid`.
The controlled entry reads that exact ref for authorization and immediately before submission; a failed read never falls back to PR metadata.
For affected behavior, integrate and update the applicable proof before continuing.
Head retains responsibility. The original Build executor performs the protected path.
Keep the permit across automated turns. A timeout never transfers it.
If a repair requires leaving the queue, use `withdraw` only when no submission is in flight.
After a repair push, use the publication wrapper's `--pr` path to refresh the same delivery before observation.
A changed head or implementation version rotates the generation and token, invalidates gate evidence, and retains an existing permit for that executor.
Read back the returned state and token. Do not re-enqueue a delivery that still holds its permit.
Before changing a held permit's target, owner, or executor, withdraw it after the no-in-flight check, then register again.
This protocol coordinates participating executors. Manual and bare GitHub commands can still move the remote base.

## Ownership and final checks

Resolve the authenticated login with `gh api user --jq .login`.
Read the base repository owner with `gh api repos/<owner>/<repo> --jq .owner`.
A personal repository qualifies when its owner is a user and the owner login equals the authenticated GitHub login. Organizations never qualify.
Branch protection does not change ownership. Do not use administrator bypasses or unauthorized GitHub auto-merge as substitutes.

Before a state change, read the live head and make sure that it equals the observed `headSha`.
Before readiness or merge, require local gates, the CI gate below, and verified independent review of the final target. A draft receipt alone is insufficient.
If the head changes, observe and cover the new target first.
If repository policy prevents the action, stop and report the actual error. Do not weaken policy.

If the final-target independent review packet is pending, stop in draft and report packet pending.
This applies regardless of CI state.
Do not run `gh pr ready` until the packet and delivery gates above are verified.
Only verified `NO_CHECKS` in a personal repository satisfies the CI gate without a passing CI run. Report it as `NO_CHECKS`.
Green requires passing CI and no confirmed blocker. For `HAS_COMMENTS`, use the observed checks after blocker assessment.
Unless the owner requires draft, run `gh pr ready <PR> -R <owner/repo>` for each Ready row.
Read back `headRefOid` and `isDraft`. Require the observed `headSha` and `isDraft=false` before reporting Ready.
If the PR remains in draft against this rule, repeat the command and read back the result.

| Repository | Result | Final state |
| --- | --- | --- |
| Any | Packet pending (any CI state) | Draft. Report packet pending. |
| Personal | Green or verified `NO_CHECKS` | Ready, then squash merge. |
| Other | Green | Ready. |
| Other | `NO_CHECKS` | Draft. Report missing checks. |
| Any | `CONFLICT` or blockers after three repair rounds | Draft. Report blockers. |

If the owner requires draft, keep draft regardless of the table.
Show the owner the wording before merge. Report it and minor decisions in the harvest packet. Wait only if asked.
Stop before pushing undisclosed security fixes or unresolved changes to scope or goals. Never merge unauthorized changes.

## End a ready-only or stopped attempt

If this attempt ends ready without an authorized merge, complete this handoff before reporting completion.
Run `handoff` immediately for a ready non-personal PR or before waiting for any human decision on a ready PR.
For Lody, cancel the recorded wait automation and read back its cancellation, including any queued continuation.
If no automation was registered, record that fact. Cancellation does not undo a completed claim.
Run the controlled handoff and read back the delivery:

```bash
uv run --no-project python <land-skill>/scripts/land-queue.py handoff <delivery-id> --token <held-token>
uv run --no-project python <land-skill>/scripts/land-queue.py show <delivery-id>
```

The handoff requires the remote PR to be open and ready at the registered head and target.
It atomically records a `ready-only` receipt, withdraws the permit, and invalidates the token and generation.
Require `state=withdrawn`, `token=null`, and the receipt's `head` and `outcome=ready-only` before reporting completion.
The PR stays ready for its authorized human or external merger. The handoff sends no merge request.
After that merger completes, `reconcile` can record its confirmed merge SHA at the handed-off head and target for dependent deliveries.
It marks that receipt as external. An open PR is not a merge receipt.
If the response is lost, use `show` to inspect that receipt before retrying.
If a stopped attempt must remain draft, cancel its automation, use `withdraw`, and read back `state=withdrawn` and `token=null`.
Do not release `submitting` or `uncertain` through either path. Report unresolved cleanup and retain the target reservation.
Use the existing reconciliation and recovery rules for an in-flight or unknown submission.
After approval, register again, refresh the evidence and reacquire the permit before merging.

## Merge and clean up

For an eligible personal PR, read its body. Build an English squash body from the approved task content.
Keep GitHub's default squash subject, including the PR number. Append `Auto-merged-by: agent` as the final non-empty line of the body.
If the body ends with a trailer block, such as `Signed-off-by`, add the trailer as the next line of that block, with no empty line.
Otherwise keep an empty line before the trailer. Use a temporary body file outside the worktree.
Check the full message: the default subject, an empty line, and the body file. Run `git interpret-trailers --parse` on it.
Run it again on the same message with the `Auto-merged-by: agent` line removed.
Require the first output to equal the second output followed by `Auto-merged-by: agent`.
Require the observed head and `isDraft=false`. Read the live head again before merge.

Write the gate attestation JSON described in [Integration permit queue](references/integration-queue.md).
Record the independent packet, local gates, CI result, blocker disposition, assessed base, and applicable merge authority.
Run the controlled entrypoint from the reviewed worktree:

```bash
uv run --no-project python <land-skill>/scripts/land-queue.py authorize <delivery-id> \
  --token <held-token> --evidence <gate-json>
uv run --no-project python <land-skill>/scripts/land-queue.py merge <delivery-id> \
  --token <held-token> --body-file <body-file>
```

Never validate a token and then run a bare `gh pr merge`.
The controlled command rechecks authorization and atomically persists `submitting` before sending the request.
Without a Merge Queue, it squash-merges with the head guard and approved body.
GitHub queue entry requires separate authorization for this PR. Without it, keep Ready and run `handoff`.
After entry (`outcome=merge-queued`), the command releases the permit. Run `reconcile` to confirm the merge.
The command owns the request and readback. Duplicate requests cannot submit concurrently.
A changed base requires a new impact assessment and authorization, not an automatic full rerun of unaffected checks.
A failed response retains `uncertain` state and reserves this target branch.
Run `reconcile` to read a confirmed merge receipt before releasing the permit.
An open PR alone does not prove that a request stopped. Do not resubmit or let a successor proceed on that evidence.
If the request did not merge, use `recover` only with proof that the old executor stopped and no request remains in flight.
The recovery audit targets the exact executor, generation, and token. Head verifies that audit before recovery.
If the PR remains open, keep its readiness consistent with the existing blocker policy and report the actual failure.

Read back the merge SHA. Accept the receipt only for a `MERGED` PR with the observed head and registered target branch.
Report [local sync](references/integration-queue.md#local-sync) separately.
In a Lody session with `lody_automation`, cancel active `land` registrations when `land` ends.
Read back `state="cancelled"` for each cancelled registration.
Do not archive the Lody session. The Duo skill keeps the session open after acceptance.
The cleanup owner follows [gmc: prune completed worktrees](../gmc/SKILL.md#workflow-prune-completed-worktrees) for the task worktree and delegated worktrees.
During land, handle only targets assigned to this task. Report cleanup results under that workflow, including retained targets and their owners.
Fetch `origin` and resolve its actual default branch. Read `git log -1 origin/<default> --format=%B`.
Require the final non-empty line to equal `Auto-merged-by: agent` and the tip to equal the PR's merge commit.
If another PR moved the tip, inspect the known merge commit and report that concurrent movement separately.
Report the PR link, merged SHA, trailer evidence, cleanup result, remaining limits, and parked owner decisions in the harvest packet.

## Organization PR review and merge

Never request reviewers or merge an organization PR without explicit authorization recorded in `authority_evidence`.
After local gates, full CI, and the final-target independent review packet pass, the original `Builder` acquires the permit, runs `gh pr ready`, runs `gh pr edit <PR> -R <owner/repo> --add-reviewer <login>` when authorized, and runs `handoff` at once.
For high-risk surfaces (migration/schema, auth, billing, public API contract, live entrypoint), require verified live-entrypoint probes before `approval-automation` or `explicit-merge`; see [evidence rules](references/integration-queue.md). If missing or unverified, stop at Ready + handoff immediately after first readiness. If `authorize` rejects after approval, run `handoff` immediately to release the held permit.
The `Builder` then generates `land-queue.py approval-automation <delivery-id> --reviewer <login>` and passes its command to `lody_automation`.
When current-head approval and `CLEAN` state wake the session, the original `Builder` runs `register`, `enqueue`, `wait`, `authorize` with `authority: "explicit-merge"`, and `merge`.

## Limits

A review bot slower than CI can speak after the bounded wait and after merge.
Bots triggered only by the ready transition run after land observation.
In other repositories, they run during human review. In personal repositories, they can run after merge.
This limit is accepted. Revisit observation when such a bot reports a real defect after merge.
Repair pushes do not trigger a new review from bots that review only once after the ready transition.
Do not add persistent watchers, retry services, or stronger review guarantees without that signal.
