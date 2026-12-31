# Independent Security Review

This contract defines when and how a security-specialized independent review
is required. It is a distinct duty from the general liability review and from
the minimum trust-boundary sweep in `liability-review/SKILL.md`.

## Applicability

Every PR must have a security applicability verdict. The independent security
review is **required** when any of these conditions hold:

- The diff touches authentication, authorization, session management, or
  credential handling.
- Untrusted input reaches a sensitive operation (database query, shell
  execution, file system write, network request, deserialization).
- The diff handles secrets, tokens, private keys, or personally identifiable
  information.
- Cryptographic operations, random number generation, or key management is
  added or modified.
- Supply chain execution paths are changed (CI/CD workflows, build scripts,
  dependency resolution).
- Existing security controls are removed, weakened, or bypassed.
- The user explicitly requests a security review.

**Exemption**: Purely mechanical changes with zero semantic delta (formatting,
generated-file refreshes, lockfile updates with no new dependencies) may record
`not applicable` with a one-line justification.

## Execution

- **Reviewer**: A fresh, read-only context that did not participate in the
  design or implementation of the change. The reviewer must not have seen the
  author's implementation reasoning.
- **Separation**: The security reviewer is a separate context from the general
  independent reviewer. One person or agent may fill both roles only if they
  are separate contexts and both contracts are fully satisfied.
- **Scope**: The security reviewer does not repeat the full general review.
  Focus on attack surface, trust boundaries, and security invariants.

## Review contract

The security reviewer must produce:

1. **Attacker model**: Who is the attacker? What capabilities do they have?
2. **Assets at risk**: What data, privileges, or operations are exposed?
3. **Trust boundaries**: Where does untrusted input enter? Where do privileges
   change?
4. **Reachable attack paths**: Concrete steps from attacker-controlled input
   to security impact. Not theoretical; must be demonstrable from the code.
5. **Negative verification**: Evidence that existing security controls still
   work (e.g., authorization checks reject unauthorized requests, input
   validation blocks injection).
6. **Coverage declaration**: Which security-relevant surfaces were traced,
   read, skimmed, or skipped. Any gap in a top-consequence surface blocks
   acceptance.

## Result format

```json
{
  "security_applicable": true,
  "target": "<mode and resolved refs>",
  "fingerprint": "<binary-diff hash>",
  "attacker_model": "<description>",
  "assets": ["<asset1>", "<asset2>"],
  "trust_boundaries": ["<boundary1>"],
  "attack_paths": [
    {
      "id": "AP1",
      "steps": "<input -> processing -> impact>",
      "severity": "P0|P1|P2",
      "reachable": true,
      "mitigated": false,
      "evidence": "<command or file:line>"
    }
  ],
  "negative_checks": [
    {
      "control": "<existing control>",
      "verified": true,
      "evidence": "<command or file:line>"
    }
  ],
  "coverage": "<traced|read|skimmed|skipped per surface>",
  "findings": [
    {
      "id": "SEC-F1",
      "priority": "P0|P1|P2",
      "title": "<title>",
      "file": "<path>",
      "line": 1,
      "failure": "<concrete attack scenario>",
      "evidence": "<command or file:line>",
      "correction": "<smallest fix>"
    }
  ],
  "verdict": "PASS|FAIL|PENDING",
  "unverified": "<missing evidence or none>"
}
```

## Integration with delivery gates

- `pre-ship`: Records security applicability. If applicable, the security
  review result must be `PASS` before `pre-ship` can pass.
- `land`: The readiness condition includes security review completion when
  applicable. A missing or pending security review keeps the PR in draft.
- `commit` / `pr-eval`: When restoring ready state, verify that the security
  review (if applicable) passed for the current head.

## Reuse and drift

- A security review bound to the same fingerprint and covering the same
  security-relevant surfaces may be reused.
- After target drift, re-evaluate security applicability. If the drift touches
  security-relevant surfaces, the security review must be repeated for the
  affected scope.
- The security review shares the same repair round budget as the general
  review (`h0` + max 3 repair rounds). Security findings enter the same
  finding ledger with `SEC-` prefixed IDs.
