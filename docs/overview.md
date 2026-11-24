# Architecture overview

This page shows how the parts of beads-orch fit together, without implementation detail. For
the details, see [Architecture](/docs/architecture.md); for daily use, start with the
[workflow guides](/docs/guide/getting-started.md).

## The parts and their jobs

- **orch** is the dispatcher: one long-running process per workspace. It reads the workspace
  configuration, looks for ready tickets, starts agents, checks their results and merges. It
  holds no opinions about the code itself.
- **Beads databases** hold the tickets, one database per repo plus one for the system repo.
  They are the single place where work, state and decisions are tracked.
- **Coding agents** run headlessly, one per ticket, each in its own role (implementer,
  planner, reviewer and so on). An agent does the work and reports back through one result
  file.
- **Git worktrees** give each agent run an isolated checkout on its own branch, so parallel
  runs never touch each other or your working copy.
- **Base and integration branches** are where finished work lands. A single ticket merges into
  its repo's base branch; the tickets of an OpenSpec change merge into an integration branch
  first.
- **The acceptance gate** is a command run by orch, not by the agent, that decides whether a
  result is good enough to go on.
- **Review roles** are agents that check the work after the gate: code review, security
  review and others. Their findings send the original ticket back for rework.
- **OpenSpec changes** describe larger features as a proposal, design, specs and tasks that
  orch turns into tickets.
- **The human** approves merges, answers questions that agents raise, and does the tasks
  that no agent can do.

```mermaid
flowchart LR
    H([Human])
    O[orch dispatcher]
    B[(Beads databases)]
    A[Coding agents]
    W[Git worktrees]
    G{Acceptance gate}
    R[Review roles]
    IB[Integration branch]
    BB[Base branch]
    OS[OpenSpec change]

    OS -->|becomes epic| B
    B -->|ready ticket| O
    O -->|starts| A
    A -->|works in| W
    A -->|one result file| O
    O -->|runs| G
    G -->|green| R
    G -.->|red: retry or rework| B
    R -->|findings: back for rework| B
    R -->|approved| H
    H -->|approval, answers, human tasks| B
    O -->|merge commit| BB
    O -->|merge commit| IB
    IB -->|whole change| BB
```

## The loop

Each pass of orch picks the next ready ticket whose role fits its database, and works it
through these stages:

1. **Run.** orch creates a worktree and branch, builds the agent's prompt from the ticket and
   starts the agent. The agent edits and tests inside the worktree and writes its result file.
2. **Gate.** orch reads the result and runs the acceptance gate on the branch. A failure sends
   the ticket back to the agent, up to a limit; then it goes to a human.
3. **Review.** A green gate creates review tickets. Reviewers raise findings, which send the
   original ticket back for rework, or approve.
4. **Approval.** Approval rules in the configuration say when a human must confirm. Until
   then the ticket waits, and a limit on waiting tickets keeps new work from piling up.
5. **Merge.** Once approved, orch merges the branch into its target and closes the ticket.

A human comes in at three points: when an agent asks a question it cannot or may not answer
itself, when a merge needs approval, and when a ticket is a task for people. Each of these
shows up as a ticket you act on; see [Questions](/docs/guide/questions.md),
[Approvals](/docs/guide/approvals.md) and [A ticket's life](/docs/guide/ticket-life.md).

## Contracts and trust boundaries

- **One result file.** An agent talks to orch through exactly one structured result file.
  Nothing else it prints or writes is interpreted. See the
  [result-file reference](/docs/reference/result-file.md).
- **Agent output is untrusted data.** orch reads only the known fields of the result and
  checks their types. Ticket text, memories and answers never turn into code or arguments.
- **The one exception** is the gate command of a ticket, its Beads metadata key `test` (ADR-0181), and it runs as
  written. It is trusted because humans and planning roles write it, and the
  [threat model](/docs/security/threat-model.md) covers why.
- **orch never pushes.** Publishing is always your decision.
- **Branches move only by orch's own merge commits.** orch never rewrites history, never
  moves existing tags and never merges without the approval rules the configuration sets.
- **Plugins cannot stop the loop.** A failing hook is logged and ignored.

## Single tickets and OpenSpec changes

A **single ticket** follows the loop above and merges into its repo's base branch.

An **OpenSpec change** is planned as a whole. It becomes an epic with its own integration
branch. Its implementation and test branches merge into that branch one by one, and review
tickets check them. Before the whole-change approval, orch archives the completed change on
the integration branch; the change as a whole then merges into the base branch. The optional
change pipeline runs afterward and can release it. See
[Changes](/docs/guide/changes.md) and [Specs](/docs/specs.md).

## Where to go next

- [Architecture](/docs/architecture.md): the full implementation description.
- [Configuration](/docs/reference/configuration.md) and [CLI](/docs/reference/cli.md):
  every setting and command.
- [Extending](/docs/extending.md): roles, prompts and plugins.
