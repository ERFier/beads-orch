# ADR-0002: Spec Kit feature folders as planning input

Status: Accepted · Date: 2026-10-05

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0012](0012-change-label-and-ticket-hierarchy.md) (D3): coverage now from `Spec tasks:` lines on tickets (plan-integrity), not result covered/skipped.

## Context

Spec Kit gives a structured front end: specification, clarification, design, task list. Its tasks are one-liners. orch's tickets need files, pasted context, test cases, a gate, a role and security labels, so that small models can finish them. Converting `tasks.md` into tickets 1:1 loses that sizing. Users who combined Spec Kit and Beads also report that the conversion step is error-prone.

## Decision

1. **A planning ticket points to a feature folder** with a `Spec: [<repo>:]<path>` line. `orch plan --spec` creates it after checking that the folder is on the base branch and inside the repo.
2. **A prompt section, not a conversion script.** The dispatcher appends the bundled `spec-kit-input.md` to planner prompts when that line is present. The planner (Opus) cuts tickets from all artefacts; `tasks.md` is a checklist.
3. **Deterministic coverage check.** When the folder belongs to the planner's repo, every task ID in `tasks.md` must appear in the result as covered or as skipped with a reason. Otherwise the plan goes back with the gap.
4. **Beads is the single progress record.** `tasks.md` is frozen after planning, and `/speckit.implement` is not used.
5. **The constitution points to the rules.** `orch spec-constitution` prints one that refers to AGENTS.md, DEVELOPMENT.md, CONTRIBUTING.md and the ADRs instead of copying them.

## Rejected alternatives

- **A script that turns each task into a ticket.** It loses the role sizing, and every ticket would need a second pass anyway.
- **Syncing ticket state back into `tasks.md`.** That creates two sources of truth and commits to the base branch.
- **Depending on a Spec Kit extension.** Early community bridges exist, but none is mature; a prompt section keeps orch independent of Spec Kit's release cycle.

## Consequences

- The coverage check needs task IDs in Spec Kit's `T001` form. Folders without a `tasks.md` are planned from spec and plan alone, without a check.
- The rules for using Spec Kit input live in one overridable prompt file. Workspaces can adapt them with `orch prompts --copy spec-kit-input.md`.
