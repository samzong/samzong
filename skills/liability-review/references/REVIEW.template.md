# Review Guide

This file is maintained by the code owners. It tells reviewers what failure
looks like in this module, which paths to skip, and what to verify beyond
generic correctness. Parent guides remain applicable; this file adds local
rules and may tighten them. An override must name the parent rule, its scope,
and its reason.

## Failure modes

Describe how this module has failed before or could fail in ways that generic
review might miss.

- <specific failure scenario with concrete consequences>
- <another failure mode>

## Paths to skip

List paths that do not need review and why.

- `<path>` — <reason, e.g., "generated file, no semantic content">

## Verification focus

What must the reviewer verify beyond "tests pass"?

- <specific behavior to trace, invariant to check, or caller to read>
- <another verification target>

## Security considerations

If this module handles trust boundaries, secrets, or sensitive operations,
describe the security invariants.

- <security invariant or attack surface to verify>

## Examples

Good:
- "Verify that `validateToken` is called before any state mutation in
  `internal/auth/handler.go`. Skipping this check allowed unauthenticated
  writes in PR #123."

Bad:
- "Make sure the code is correct." (too generic)
- "Follow best practices." (not actionable)
