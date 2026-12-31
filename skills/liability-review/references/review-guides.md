# REVIEW.md discovery and inheritance

A `REVIEW.md` is optional, code-owner-maintained review guidance. It records
module-specific failure modes, verification focus, and justified review
exclusions. Do not create or modify it during a read-only review.

## Discover applicable guides

Resolve the target before loading guides so that each guide comes from the same
candidate revision as the reviewed code. For every changed or included untracked
path, walk from the repository root through each parent directory to that path's
directory. Load every `REVIEW.md` on that chain. Do not read guides in unrelated
modules.

For example, a change to `internal/auth/login.go` loads all existing files in:

```text
REVIEW.md
internal/REVIEW.md
internal/auth/REVIEW.md
```

For a local target, hash loaded files with `git hash-object <file>`. For a PR
target, read the guide at the exact reviewed head, using the repository's
read-only API or a local object already verified to belong to that head; never
substitute the working tree's different revision. Record unavailable guides as
unverified rather than treating them as absent.

## Apply inheritance

Parent rules remain applicable. A child guide adds module-specific rules and
may make a parent rule stricter. The nearest rule governs only the exact rule it
explicitly overrides; it does not replace the whole parent file.

- An override names the parent rule, its scope, and the reason. Record every
  override in the verdict. An unstated conflict is an ambiguity to resolve by
  reading code and contracts, not permission to choose the weaker rule.
- A `Paths to skip` entry may narrow inspection only for its stated path and
  reason. It cannot waive a required repository gate, evidence requirement,
  security review, public contract, or verification of an affected caller.
  If current code makes the skip justification stale, report the conflict and
  cover the affected behavior.
- Guides do not redefine owner requirements or make a suspected defect true.
  A claim still needs current code or runtime evidence under the main contract.
- Deduplicate identical inherited rules without losing their source paths.

Record this receipt:

```text
REVIEW.md: <path @ content-hash> — <applicable rules and affected paths>
Overrides: <child rule → named parent rule, scope, reason; or none>
REVIEW.md gaps: <unreadable or unverified guides; or none>
```

Use `REVIEW.md: none` only after discovery finds no applicable guides. Hash
receipts alone do not prove compliance; the review must apply the rules in its
findings, coverage, verification, or explicit exclusion rationale.

## Improve guides through the existing feedback route

After delivery, a recurring repository-specific failure class may qualify as a
`REVIEW.md` proposal under `retro`'s admission filters and `duo`'s
post-delivery feedback contract. Propose the exact file and entry with its
evidence. Do not create or update the guide until the owner selects that item.
Use the owning module's nearest guide; create a root guide only for a rule that
applies across the repository. Prefer a deterministic check when it can enforce
the invariant, and retain the guide for judgment that a check cannot express.
