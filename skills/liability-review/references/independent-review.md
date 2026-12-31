# Independent reviewer

Honor explicit user reviewer or model constraints. Prefer an available delegation path permitted by the active runtime. A fresh
in-runtime subagent must receive only the self-contained packet and evidence
contract, never a fork of this session (`fork_turns: "none"` where supported).
Independence requires separate context, not a different model or vendor.
Fresh context means the reviewer did not read the author's conversation or implementation reasoning and did not design or draft the change.
Reporting review findings on a prior fingerprint of this change is not advice. Designing, drafting, or consulting for the author is.
When the change adopts a reviewer's suggested correction text, the reviewer records that limit in its verdict.
The author, its consultants, and a host that read that reasoning cannot supply this pass. Reading the self-contained packet is permitted.

Use Confer as a fallback when that path is unavailable or fails to produce a
valid result. Choose an available reviewer from
[`reviewers.json`](../assets/reviewers.json); its entries are exact `agent`,
`model`, and `reasoning_effort` presets, not a mandatory attempt order. Read
the current `confer` skill only when using that path, and follow its room,
seat, and delivery mechanics; never invoke participant CLIs directly.
Liability Review owns the evidence packet and attempt deadline, not Confer
lifecycle semantics. Never install or repair a review transport during a
read-only review.

For Confer, resolve the current host agent and pass it as
`host_agent` when creating rooms. Confirm the returned `room.host_agent`; if
the author cannot be determined, return `INPUT_ERROR` instead of claiming an
independent pass.

Use the same room for fallback attempts, following Confer's current
host-session reuse rule. When a new room is needed, request only the selected
reviewer seat. In a reused room, use `add_seat`
to start the review in a fresh private seat. Confirm from `create_room` or
`add_seat` that the actual seat matches the requested agent, model, and effort
and was not replaced. For each later attempt, use `add_seat`
with a short unique name in the same room and perform the same check. Retire an
unexpected replacement without messaging it, then try another available reviewer.

Send every reviewer packet privately to only its seat. Poll the same delivery
with `wait_output` calls no longer than `60000` milliseconds until it completes
or reaches a total attempt deadline of `600000` milliseconds. A timed-out poll
or `session_pending` is live work, not a failed attempt. Advance only after an
explicit failed delivery, the total attempt deadline, or a completed but
invalid result. If Confer MCP registration is missing, this fallback is
unavailable. Stop after the first valid independent packet result. Do not repeat the review for model diversity.

## Final-target independent review packet

This section is the canonical contract for the final-target independent review packet.
One fresh-context pass covers delivery-loop refutation, the T2 adversarial review, and the Lody Review session.
Do not schedule separate passes for those duties on the same covered fingerprint.

The caller supplies one self-contained packet:

- Repository path, exact mode and resolved refs, binary-diff fingerprint, and relevant input hashes.
- Accepted goal, exclusions, owner decisions, supported-use context, and acceptance commands with observed results. Label unknown facts.
- Diagnosis items 1–5 from the Diagnosis Exit Gate in `../systematic-debugging/SKILL.md`, with witnesses or explicit reasons they do not apply.
- The completion list from the repository's delivery contract, including corrections to earlier findings. Mark each item done, not applicable with a reason, or unverified.
- The exact target for liability review under the review objective and evidence contract in `../SKILL.md`. Include known blocking findings without the author's wider reasoning.
- **Security applicability**: Whether the independent security review contract in `references/security-review.md` applies, and if so, its result or pending status. The general reviewer consumes the security result; it does not re-execute the security review.
- **Finding ledger**: The current projection of the finding table from `$XDG_STATE_HOME/liability-review/<slug>/`, including F-IDs, root causes, instance status, and cycle/round numbers.
- **Review context receipt**: The paths and content hashes of any `REVIEW.md` files discovered and loaded, plus the applicable rules declared by those files. The receiving reviewer independently loads and verifies the applicable guides at the exact target under `references/review-guides.md`; a supplied receipt alone does not establish that the rules were applied.

The reviewer independently checks the diagnosis and completion list against current evidence and reviews the exact target for defects.
For every known blocking finding, challenge validity, consequence, exposure, recovery, and the blocking rationale.
`REFUTED` requires E0/E1 evidence. `STANDS` or `UNDECIDED` keeps the finding pending.
Search for additional defects in the same pass. Zero new findings is valid. When known findings are supplied, do not label this search a cold review.
For a non-delivery review, mark diagnosis or completion duties not applicable with a reason rather than inventing inputs.

Use any review delegation permitted by the active runtime: a fresh subagent, a Lody Review session, or Confer.
Honor explicit role and reviewer constraints. A role that cannot delegate review asks its authorized host to obtain the pass.
A missing slash command or one unavailable transport does not establish that independent review is unavailable.
A fresh-context review bound to the same fingerprint satisfies this contract if its recorded coverage includes all applicable duties.
The author or a design consultant for this change cannot supply the independent pass.

The receiving reviewer completes these duties in its own fresh context. Its result is the independent pass for this round, including a T2 target; it must not request another refutation or finder pass.
Instruct the reviewer not to delegate, invoke review skills recursively, edit files, stage, commit, or write inside the repository.
Do not provide the author's conversation or implementation reasoning. Return one JSON object:

```json
{"target":"<mode and resolved refs>","fingerprint":"<binary-diff hash>","diagnosis":[{"item":1,"status":"SUPPORTED|REFUTED|UNVERIFIED|NOT_APPLICABLE","evidence":[{"level":"E0|E1","ref":"<command or file:line>","quote":"<observed output or code>"}],"note":"<reason>"}],"completion":[{"item":"<input item>","status":"DONE|NOT_APPLICABLE|UNVERIFIED","evidence":[],"note":"<reason>"}],"results":[{"id":"F1","verdict":"STANDS|REFUTED|UNDECIDED","evidence":[],"note":"<refutation>"}],"findings":[{"priority":"P0|P1|P2","title":"<title>","file":"<path>","line":1,"failure":"<failure path>","evidence":[],"risk":"<impact, supported exposure and recovery>","disposition":"<block or defer and why>","correction":"<smallest correction>"}]}
```

Return one result per known blocking finding, in input order, and one result per diagnosis and completion item.
Use empty `results` or `findings` arrays when their inputs or supported findings are empty.
The caller verifies cited evidence and coverage before adopting the result.
After target drift, inspect the delta and re-anchor or supplement only affected duties under the re-review contract.
After an independent PASS, commit the reviewed target locally before integrating default-branch drift. If synchronization is optional and no text conflict exists, do not reintegrate or repeat review solely for default-branch movement.
For reintegration caused only by default-branch movement, review the merge-resolution delta: manual hunks, range-diff, and an interaction list for overlapping files. Bind the prior PASS and the supplement to the resulting target. Run conflict-affected checks locally and confirm regenerated output has no drift. CI runs the full gates before readiness.
If manual resolution touches persistence, authentication/security, money, concurrency, or public contracts, repeat the full review of affected duties. Other author changes follow the ordinary drift contract.
Do not repeat a covered pass solely because another workflow requests the same duties.

## Security review integration

When the independent security review contract in `references/security-review.md`
applies, the final-target independent review packet must include its result.
The general independent reviewer does not re-execute the security review; it
verifies that the security result is present, covers the correct fingerprint,
and has no blocking findings. A pending or missing security review (when
applicable) has the same effect as a pending general review: the target cannot
reach `ACCEPT_LOCAL` or `MERGE`.

## Re-review anchor

For re-review rounds, the packet must include:
- The immutable base tree/commit and candidate tree/commit used for the
  binary diff.
- The previous review's fingerprint and verdict.
- The finding ledger's current state, including which F-IDs are open,
  fixed-verified, or withdrawn.
- The repair round number (`h0`, `h1`, `h2`, `h3`) and whether a new cycle
  was justified by changed scope or approach.

## Delivery and availability

Extract one JSON object from a plain or fenced response, then reject malformed
shapes, missing or extra result entries, evidence below E0/E1 for a blocking
claim, and any result that cannot be bound to the exact fingerprint. Name the
completed reviewer agent in the verdict's `Tier` and `Self-audit` lines.

When the reviewer uses the same agent product as the author, record
`<reviewer agent> (same product, separate context)` in the verdict.
Attempt the permitted delegation paths before declaring the pass unavailable. If none produces a valid result, record
`independent passes: not available`. A `T2` target then cannot reach
`ACCEPT_LOCAL` or `MERGE`: return `REQUEST_CHANGES` (local) or `HOLD` (pr)
naming the pending pass. The user may lift this with the literal reply
`豁免`, recorded in the verdict.
