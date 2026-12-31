---
name: liability-review
description: Read-only review of a local diff or existing PR for correctness, evidence, and maintainer risk. Use pr-eval for existing review comments.
---

# Liability Review

Decide whether a change deserves maintainer responsibility. Review the exact
artifact, not an imagined patch. Technical evidence establishes a defect; user
and operational consequences justify investment; the cost of delay determines
urgency. Findings require a concrete failure path and inspectable evidence.

This skill is read-only with respect to the repository: do not edit files,
create files anywhere inside the worktree, mutate the index, create commits,
push, post comments, submit reviews, merge, or change PR state. Put behavioral
probes and scratch files, including a throwaway module that references the
repository by path, in the disposable scratch location that AGENTS.md defines
(a new `mktemp -d /Volumes/git/scratch/<task>-XXXXXX` directory when it is mounted). This location is
`<scratchpad>` below. Delete your scratch before you return the verdict, and
keep the evidence that the verdict needs in the verdict itself. Running
builds and tests is allowed; gitignored build artifacts are an acceptable side
effect. Any other worktree mutation voids the review.

Use Chinese for analysis and verdicts. Keep commands, paths, symbols, and quoted
repository text in their original language.

## Choose a mode

- `local`: uncommitted, staged, branch, or commit diff in the current repository.
- `pr`: an existing GitHub PR identified by URL, number, or current branch.

Infer `pr` only when a PR is explicitly identified. Otherwise use `local`. If
the target cannot be resolved to one immutable comparison, return `INPUT_ERROR`.

## Repository review guides

For both `local` and `pr` modes, read
[REVIEW.md discovery](references/review-guides.md) after resolving the changed
paths. Apply every applicable guide from repository root to changed directory.
Record the loaded paths, content hashes, inherited rules, and explicit overrides
in the verdict. A receipt proves which rules were supplied; findings and
verification must show how the applicable rules were applied.

## Local target adapter

Start with `git status --short --branch`, applicable repository instructions,
and the exact request.

Resolve one target:

- `--staged`: `git diff --cached --binary`
- `--uncommitted`: `git diff HEAD --binary`, plus every relevant untracked file
  selected from `git status --short`; list any excluded untracked paths
- `--base <ref>`: resolve `git merge-base HEAD <ref>`, then review that base to
  `HEAD`
- `--commit <sha>`: resolve the full SHA, then review `<sha>^!`

Record the resolved refs and a fingerprint of the reviewed content with
`git hash-object --stdin`. For included untracked files, record each blob hash.

Read surrounding code and all relevant callers, tests, contracts, and canonical
owner modules. A staged target may coexist with unrelated local work, but do not
claim a runtime verifier covered the staged snapshot when other worktree changes
could have affected that command.

## PR target adapter

For `pr` mode only, read [PR target](references/pr-target.md) to resolve the
exact head, checks, and review threads before triage. Skip it in `local` mode.

## Review objective

Evaluate the accepted goal and reviewed action within owner constraints and
exclusions. Code proves behavior, not demand; do not invent user scale, product
stage, or owner priorities. Supported use comes from repository instructions,
`CONTEXT.md`, the exact request, and explicit owner statements; when none of
them states it, label it unknown and do not downgrade on that basis. Missing
context warrants a question only when it changes the decision.

Judge the patch and proposed corrections against that goal. Before judging code
quality, check that the chosen mechanism actually serves the complete outcome.
Challenge added guarantees, state, retries, fallbacks, compatibility, or controls
when they have no demonstrated role in the accepted need. A smaller diff or fewer
lines is not a substitute for this judgment; necessary behavior must remain.
Flag anti-pattern line compression (single-line control statements, positional
tuples, cryptic abbreviations, weakened or omitted assertions) and, when a PR
adds 251–400 counted lines, check whether a simpler design could eliminate the
need for the added work. Verify the acceptance boundary and the cost of splitting.


- Identify who encounters the failure, under which supported workload and
  environment, and which user task or operational obligation suffers. Separate
  computational hot paths from user-critical paths; consider repeated daily
  friction and first-use blockage without automatically ranking either higher.
- Use the quantity that drives cost (files, requests, concurrency, storage), not
  total users as a proxy. An extreme benchmark or code smell alone does not
  establish real-use performance harm; missing measurements do not prove safety.
- Separate disproven candidates, unverified risks, and confirmed defects. For a
  confirmed defect, weigh benefit and cost of delay against correction effort,
  regression risk, maintenance burden, and displaced work. Explain a causal
  trade-off, not an invented numerical score. Deferral needs a reason and a
  concrete condition for reconsideration; it is not evidence that a defect is fake.
- Preserve required gates and explicit contracts. Low frequency or small scale
  does not excuse security exposure, irreversible loss, or a blocked critical
  task. Credible future exposure and long remediation lead time can justify
  action before incidents; speculative growth cannot.

## Triage

After resolving the target, classify the change. The tier is set by what the
diff touches, never by line count — a one-line change to a top-consequence
surface outranks five hundred lines of fixtures:

- `T0`: purely mechanical — generated-file refreshes, formatting, lockfiles,
  typo fixes with zero semantic delta. Run fingerprint discipline plus the
  repository gate; skip the liability gates.
- `T1`: reversible change touching no top-consequence surface. The standard
  single-pass contract.
- `T2`: the diff touches any top-consequence surface — persistence and
  migrations, security and trust boundaries, money, concurrency, public
  contracts and serialized formats — or is hard to reverse (applied
  migrations, released artifacts, protocol or schema changes). Full contract
  plus the adversarial protocol below.

**Semantic boundary examples**:
- Operational documentation that changes deployment permissions, credential
  handling, recovery steps, or deletion procedures is evaluated by those
  operational consequences, not as "just docs".
- Test modifications that delete or weaken security assertions, required
  gates, or contract protections are evaluated by the protection lost, not
  as "just tests".
- A single-line authorization check, persistence schema change, or public
  contract modification is `T2` regardless of diff size.
- Generated files and lockfiles are examples, not automatic exemptions;
  verify that no semantic delta exists before assigning `T0`.

Escalation is one-way and triggered only by facts: a finding, or a newly
discovered top-consequence surface. Doubt about which surfaces the diff touches
is resolved by reading until the answer is known, never by escalating. A tier is
never lowered mid-review, and an initial `T0`/`T1` call is never a reason to
stop digging. Record the tier and its trigger in the verdict. The expensive
failure mode of tiering is the innocent-looking one-liner classified low, so
enumerate the changed surfaces (see Coverage) before recording the tier.

## T2 adversarial protocol

For a `T2` target, obtain the final-target independent review packet in `references/independent-review.md`.
That canonical contract defines the single independent pass, its duties, delivery paths, and unavailable-review handling.
A reviewer receiving that packet completes the pass itself. It must not delegate or request another independent pass, including for T2.
Reuse a valid packet bound to the same fingerprint and applicable coverage.
Verify the reviewer's evidence before adopting or withdrawing a finding.

## Evidence discipline

Label the strongest evidence behind every claim:

- `E0`: executed during this review — the command and its observed output.
- `E1`: current code quoted at `file:line` with a closed causal chain.
- `E2`: external or platform semantics believed from docs or memory, not
  exercised here.
- `E3`: assumption.

Rules:

- Evidence may cite only commands actually executed during this review. Naming
  a check that never ran is fabrication, even when the conclusion happens to be
  right.
- `P0`/`P1` require every load-bearing link of the failure path at `E0` or
  `E1`. When a finding rests on an `E2`/`E3` premise, either upgrade the
  premise cheaply (run it, read the vendored source, read the authoritative
  doc) or cap the finding at `P2` / move it to `Unverified`.
- Attempt to refute each finding before reporting it: search for the guard,
  caller-side check, test, or configuration that would prevent the failure.
  Report the finding only if the refutation fails, and record what you checked.
- Record the fingerprint and relevant inputs for verification. A final verdict
  must cover the current complete target; carry earlier evidence only after the
  drift/re-review checks establish that its behavior, inputs, and environment
  still match. Do not treat a changed fingerprint as automatic invalidation of
  every independent check.

## Drift protocol

Recompute every recorded fingerprint (and `headRefOid` in PR mode) immediately
before the verdict. If anything changed:

For default-branch-only reintegration, use the merge-resolution delta contract in [Independent reviewer](references/independent-review.md#final-target-independent-review-packet). Other drift follows these steps.

1. Diff the drifted content against what was reviewed.
2. If the drift is disjoint from every file cited in a finding and from every
   input an executed verifier depended on, re-anchor: record `old → new`
   fingerprints, state the disjointness evidence, and continue.
3. Otherwise inspect the full delta, update affected findings, and rerun every
   load-bearing verifier whose inputs or behavior changed. Re-anchor the final
   verdict only after the complete target is covered; retain demonstrably
   unaffected evidence with its provenance. Return `INPUT_ERROR` (local) or
   `HOLD` (pr) if the new target cannot be resolved or safely reviewed within the
   current request. Never silently apply stale evidence to changed behavior.

## Coverage

Before deep review, enumerate the changed surfaces and rank them by
consequence: the top-consequence surfaces from Triage first, then everything
else. Spend depth by rank, not by file order.

- The verdict declares coverage honestly per surface: `traced` (callers and
  tests read, behavior exercised), `read`, or `skimmed`/`skipped`. One line
  suffices for a small diff. A declared gap is acceptable; silent truncation
  is not.
- `ACCEPT_LOCAL`/`MERGE` require every top-consequence surface traced; a gap
  there forces `REQUEST_CHANGES` or `HOLD` instead.
- When the diff touches a trust boundary, run the minimum security sweep and
  note it in one line: untrusted input paths, injection (shell, SQL, path,
  template), secrets in code, logs, or written artifacts, authorization
  changes, unsafe deserialization or file handling.
- **Security applicability**: Assess whether the change triggers the independent
  security review contract in `references/security-review.md`. Record the
  applicability verdict in the review output. The minimum sweep above does not
  substitute for the independent security review when that contract applies.

## Common liability gates

Evaluate only decision-relevant behavior:

1. **Need**: the patch addresses a reproduced bug or an accepted requirement
   and connects to the review objective. Reproduction alone does not justify
   investment; PR prose alone does not prove owner acceptance. An explicit
   owner request satisfies this gate; a fake-need judgment on an
   owner-requested fix is a `Deferred` observation, not a finding.
2. **Invariant and root cause**: for a bug, state the broken invariant and show
   why the patch fixes the cause rather than one symptom.
3. **Owner boundary**: the behavior lives in the canonical owner; repeated
   call-site patches are challenged when one shared seam owns the invariant.
4. **Patch mapping**: every semantic change maps to the accepted need. Flag
   unrelated behavior, compatibility scaffolding, and speculative flexibility.
5. **Correctness**: trace inputs, outputs, errors, cleanup, retries, concurrency,
   trust boundaries, persistence, compatibility, and callers only where the
   diff makes those risks relevant. Apply these narrow checks only when the
   diff and required files establish the contract:
   - `LR-PRECONDITION`: trace required validation before writes, deletion, or
     external actions. Flag a side effect that occurs before its prerequisite.
     Exclude preparation that the visible contract permits before validation.
   - `LR-FAILURE`: trace errors to the caller's result, exit status, or state.
     Flag a discarded failure or a success result after a required step fails.
     Exclude explicit best-effort work whose failure cannot invalidate success.
   - `LR-CLEANUP`: trace acquired resources and temporary state through success,
     failure, cancellation, and other terminal paths. Flag missing release or
     reset required by the visible lifetime. Exclude ownership transferred to
     another cleanup path or state intentionally retained for recovery.
   - `LR-INPUT-BOUNDARY`: compare all accepted input forms with the same visible
     constraint, including aliases, normalized names, and boundary values.
     Flag an accepted form that bypasses, or lacks, a check the visible contract
     requires. Exclude validation guaranteed upstream for every caller.
6. **Verification**: run or inspect the narrowest credible executable evidence
   for the changed behavior. Model agreement, code reading, and generic green CI
   do not replace a missing behavior-level verifier.
7. **Blast radius**: search for sibling paths, residual references, generated
   artifacts, migrations, and external contracts affected by the change.
   `LR-DOC-CONTRACT`: compare affected instructions, examples, and comments with
   current commands, defaults, and behavior. Flag a concrete contradiction.
   Exclude labeled historical or future behavior and wording preferences.
8. **Test audit**: audit added, modified, and retained tests within the diff scope
   under the [global test policy](../../AGENTS.md#evidence-and-completion).
   For each added or modified test, name its product or business assumption or an operational check that policy protects.
   If neither applies, report a finding with correction "delete".
   `LR-TEST-DISCRIMINATION`: trace fixture setup, the exercised
   branch, and assertions. Flag a test that accepts both correct and broken
   behavior, or never reaches the claimed path. Exclude configuration tests
   that distinguish a required policy or generated contract. Missing execution
   evidence alone does not establish this static defect. Tombstone shapes and
   other implementation-only tests are findings with correction "delete", not "reword".
   Use [simplify's test candidates](../simplify/SKILL.md#tests-and-checks) to identify them, including duplicate cases and test ratchets.
   Do not run differential mutation during review.
   If the diff deletes tests and keeps the product code that they exercised, and the language has a mutation testing tool, make sure that the author ran [simplify's differential mutation rule](../simplify/SKILL.md#tests-and-checks).
   If that evidence is missing, report a finding.
   When an implementation-only test has unclear value, prefer a "delete" finding. The caller applies the differential mutation rule before the caller keeps the deletion.
   This preference never applies to an evidenced product or contract assumption.
   Do not flag operational checks protected by the global test policy for deletion.
   The existing exception remains: a negative or
   regression test stands when the failure or absence it locks is itself a
   current API, security, or persistence contract that existing coverage
   misses. For any test presented as a regression guard, verify it fails against
   the pre-change code: export the base revision outside the repository with
   `git archive <base-sha> | tar -x -C <scratchpad>/base-<short-sha>`, copy
   the added or modified test files in, symlink dependency directories from
   the main worktree when needed, and run the narrowest test command there.
   Never use a worktree, checkout, or stash for this. When the base cannot be
   built or run at proportionate cost, record the test as `regression guard
   unverified` at `P2` instead of blocking. A regression test that passes on
   the unfixed base protects nothing. The
   inverse is equally a finding: deleting or weakening an assertion that
   guards a still-supported product or business assumption or contract, or an operational check that the global test policy protects.

- Urgency, business impact, or forceful prose never lowers the bar; demand a
  narrower scope and stronger proof when pressure is high.
- Reject false-PR shapes: speculative hardening, refactors presented as bug
  fixes, fallback without failure evidence, test-passing fixes in the wrong
  owner, and PR claims stronger than code evidence.
- Check user/invariant, implementation/owner, and operations/rollback views,
  then choose a verdict. The final answer must not be neutral.

Verify reviewer or tool claims against code or runtime before adopting them.
Zero findings is valid. Do not manufacture nits to appear thorough.

## Findings

Report only concrete defects or missing decision evidence:

- `P0`: critical actual risk requiring immediate containment, such as widespread
  irreversible loss, an exploitable severe security breach, or a severe outage.
- `P1`: material actual risk that warrants blocking the reviewed action until
  corrected or explicitly accepted by the owner. Justify the impact, exposure,
  and recovery burden; reproducibility alone is insufficient.
- `P2`: a concrete, bounded defect suitable for follow-up without blocking the
  reviewed action; never use this priority for taste.

Separate defect validity, consequence severity, remediation priority, and the
blocking decision. `T0`–`T2` determine review depth, not defect severity. A stable
controlled reproduction proves the failure path exists, not that users commonly
encounter it; a confirmed defect does not automatically block merge or release.

For each finding, assess impact and affected scope, triggering conditions and
likelihood in supported real use, detectability, recoverability, and recovery
cost. Distinguish automatic recovery, manual repair, and irreversible loss;
losing reconstructible registration metadata is not equivalent to losing user
content. Support likelihood with observations or explicit exposure assumptions;
label it unknown when evidence is missing rather than inventing a frequency or
treating uncertainty as low risk. Evidence confidence qualifies the assessment;
it does not replace it.

State why the assessed risk and cost of delay justify blocking the specific
reviewed action, or why correction can be deferred and what would reopen it.
Preserve explicit owner constraints and mandatory verification gates; distinguish
a pending gate from a demonstrated high-impact defect.

Each finding must include `file:line` or PR evidence, the failing scenario, why
current handling is insufficient, and the smallest viable correction. Deduplicate
the same root cause. Assign each finding a stable ID (`F1`, `F2`, …) that
persists across review rounds of the same change. When one of the narrow
checks applies, use `- [P1][F3][E0][LR-…] <title>` with its rule ID.
Omit `[LR-…]` when no narrow check applies.

## Re-review rounds

When re-reviewing the same logical change after fixes:

- Resolve and fingerprint the new target as usual.
- Verify each previously blocking finding closed with fresh `E0` evidence —
  never accept the fixer's word or a green gate alone.
- Review the full delta since the last reviewed fingerprint and trace its
  affected boundaries. Reuse checks and findings whose relevant inputs remain
  unchanged; do not repeat an independent pass unless the new delta, a changed
  failure hypothesis, or a required gate justifies it.
- Carry finding IDs forward with status `open`, `fixed-verified`, or
  `withdrawn`. Include concrete defects discovered by another workflow in this
  same ledger after verifying them. Previously accepted scope and authorization
  stay accepted absent a material change.

### Repair round budget

A review cycle consists of an initial review (`h0`) followed by at most three
repair rounds (`h1`, `h2`, `h3`). The budget applies to the same logical change
across all entry points (`liability-review`, `pr-eval`, `land`). Nested calls
do not double-count.

- **Reset conditions**: Only new evidence that materially changes the target,
  scope, or accepted goal justifies a new cycle. Changing reviewer, session,
  Skill, or base ref does not reset the budget.
- **Non-counting events**: False positives, duplicate findings, non-blocking
  suggestions, and withdrawn claims do not consume a repair round.
- **Exhaustion**: After `h3`, if blocking findings remain, stop automatic
  repair and enter diagnosis: analyze requirements, root cause, implementation
  direction, and reviewer accuracy. Do not continue mechanical patching.
- **Diagnosis gate**: Use the Diagnosis Exit Gate from
  `systematic-debugging/SKILL.md` to structure the analysis. A new cycle
  requires a documented diagnosis conclusion that justifies changed scope or
  approach.

### Incremental review boundary

For each re-review, use fixed immutable endpoints:

```sh
git diff --binary --full-index <base-tree> <candidate-tree>
```

Record both endpoints and the binary-diff fingerprint. Do not use `staged`
(it misses unstaged/untracked), single commits (they may miss accumulated
fixes), or dynamic `base..HEAD` (it may select wrong baseline or include
unrelated drift).

**New blocker attribution**: A finding qualifies as a new blocker only if the
current delta introduces it, exposes it, or materially aggravates it.
Pre-existing issues that the delta does not touch are recorded separately and
do not expand the current PR scope.

**Old blocker verification**: Previously blocking findings must be verified
closed regardless of whether their location changed in the current delta.
Moving the base cannot hide an open blocker.

### Sibling findings completeness

For each root-cause group, the initial review must enumerate all confirmed
instances or explicitly declare the unsearched scope:

- Search affected callers, sibling paths, configuration surfaces, and generated
  artifacts for the same failure mechanism.
- Group by shared invariant violation, common root cause, or unified fix
  mechanism — not by error message text or file name.
- Different permission boundaries or transaction contexts require separate
  verification even for similar symptoms.
- The current repair scope includes only instances introduced or aggravated
  by the current delta. Pure pre-existing instances are listed separately.

**Closure condition**: A root-cause group is closed only when every in-scope
instance is verified fixed. Fixing one instance while leaving another
unaddressed keeps the group `open`.

### Finding identity across rounds

- **Same root cause, different wording/head/reviewer/session**: Retain the
  original F-ID. Do not create a duplicate finding or republish the same claim.
- **Incomplete fix**: Update the original finding with new instance status and
  verification results. Do not open a new F-ID for the same root cause.
- **Genuinely different root cause**: Create a new F-ID and link it to the
  related finding, explaining the difference.
- **Re-review output**: List only new or changed findings. Do not repeat
  previously published findings verbatim.

### Finding ledger

Maintain a lightweight finding table in `$XDG_STATE_HOME/liability-review/<slug>/` (default `~/.local/state/liability-review/<slug>/`):

```
F-ID | Root cause / invariant | Instances & unsearched scope | Source aliases (thread/comment/reviewer) | First/current fingerprint | Status | Verification evidence | Cycle/round
```

The independent review packet carries the current projection of this table.
`liability-review` owns the contract; `pr-eval` and `land` map external sources
to the same ledger.

## Verdicts

Local mode:

- `ACCEPT_LOCAL`: exact target is stable, no blocking finding remains, top
  surfaces are traced, and the relevant verification is sufficient.
- `REQUEST_CHANGES`: a risk-justified blocking defect or required verification
  gap remains; non-blocking defects alone do not require this verdict.
- `REJECT_LOCAL`: the patch solves the wrong problem or has a fundamentally
  unacceptable owner/scope shape.
- `INPUT_ERROR`: the target is missing, ambiguous, or has drift that has not
  been resolved and covered by the updated review and verification.

PR mode:

- `MERGE`: exact head is stable, no blocking finding remains, required checks
  pass, and merge/review state is acceptable.
- `HOLD`: evidence or external state is pending, missing, or stale.
- `REQUEST_CHANGES`: the current head has a concrete correctable defect whose
  assessed risk justifies blocking merge.
- `REJECT`: the change solves the wrong problem or should not enter the codebase
  in its current shape.
- `INPUT_ERROR`: repository or PR resolution failed.

`MERGE` is impossible when the PR is draft, a required check is pending or
failing, mergeability is conflicting or unknown, a verified blocking review
thread is unresolved, required decision evidence is missing, or a head change
has not been resolved and covered by the final review and verification.

## Output

Lead with the verdict and findings. Scale the report to the diff — a small
clean diff earns a short report. Do not emit a fixed multi-section essay, and
do not embed option menus; the verdict is the decision.

```text
Verdict: <verdict>
Target: <mode, refs or PR URL, fingerprint (old → new if re-anchored)>
Objective: <accepted user outcome, reviewed action, acceptance evidence; n/a for T0>
Tier: <T0|T1|T2 — trigger; for T2: packet <reviewer id|not available>>
Coverage: <per-surface depth, or "full" for small diffs; security sweep note when relevant>
REVIEW.md: <paths loaded, content hashes, applicable rules; or "none">
Security applicability: <applicable|not applicable — trigger; if applicable: security review result or pending>
Repair round: <h0|h1|h2|h3; cycle justification if new cycle>

Findings (omit [LR-…] when no narrow check applies):
- [P1][F3][E0][LR-…] <title> — <file:line>
  Failure: <concrete scenario>
  Evidence: <executed command and output, or quoted code>
  Risk: <impact/scope; real-use likelihood and basis or unknown; detectability; recovery/cost>
  Disposition: <block or defer; cost of delay versus correction risk/cost; reopen condition if deferred>
  Refutation: <what was checked that could have killed this finding>
  Correction: <smallest viable change>
  Gate: <contract check that should have gone red, or none → gate-miss candidate (class); n/a when merge-gate is out of scope or no contract exists>

Verification: <commands → results, each bound to the fingerprint it ran under>
Unverified: <missing evidence, or none>
Gate gaps: <verification run by hand with no contract check, or none; n/a when merge-gate is out of scope or no contract exists>
Self-audit: fingerprints <clean|re-anchored|non-disjoint drift>; probes outside repo <yes|n/a>; all cited commands executed <yes>; independent passes <reviewer id|reviewer id (same agent, separate process)|fresh subagent|not available|n/a>; REVIEW.md loaded <yes|none>; security review <passed|pending|not applicable>
```

Omit `Findings` when empty. Keep non-blocking observations to at most three,
labeled `Deferred`; they do not change the verdict. The `Gate` and `Gate gaps`
lines apply only within [merge-gate](../merge-gate/SKILL.md)'s repository scope
when merge-gate creation is active (when paused, set both to `n/a` and do not
create or suggest `gate-miss` / `gate-false-block` ledger entries).
Within that scope, they answer against the repository's `## Merge gate` contract
and feed the caller's ledger. They do not change the verdict. Outside that scope,
continue the requested review and report concrete defects and missing proof.
Do not propose the merge-gate mechanism. The self-audit line is
mandatory: answer it from what actually happened, and a dirty answer must be
stated in the verdict, never silently normalized.
