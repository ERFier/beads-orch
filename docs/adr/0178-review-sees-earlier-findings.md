# ADR-0178: A code review sees the previous round's findings

Status: Accepted · Date: 2026-11-13
Amends: ADR-0036 D2
Supersedes: none

## Context

ADR-0036 D2 made the review prompt identical in every round (REQ-210) so a reviewer could not tell that an earlier review had asked for changes. Since 2026-11-12 reviews run mostly on codex-terra and name new findings each round that were already in the code at round 1; 16 tickets were replanned for "too many review rounds". Reporting findings by appeal (ADR-0036 D1) is not enough.

## Decision

1. From round 2 on, the prompt of a code review (the `reviewer.md` role prompt) holds the previous round's findings of the ticket as escaped data in a fence longer than any backtick run inside it, bounded by the prompt budget, together with the commit that review looked at. The reviewer confirms each finding is fixed, reviews the whole diff again and marks a new finding on code unchanged since that commit `"late": true`.
2. The security reviews stay round-independent: ADR-0036 D2 and REQ-210 still hold for them. A review is a security review when its role is the configured `general.security_review_role`, never by the name of its prompt file; the change security review never gets the section.
3. The result may carry an optional `checklist` and per-finding `late`; both are ignored when absent or malformed. orch journals the findings and late findings of each review run and `orch metrics` shows them per tool.

## Rejected alternatives

- **Keep every review round-independent.** The drip then continues.
- **Send the findings to security reviews too.** No measured need, and it would give up their independence.

## Consequences and risks

- A code reviewer can anchor on the earlier findings; the instruction to review the whole diff again and the checklist counter this, and the late-finding count shows whether it works.
