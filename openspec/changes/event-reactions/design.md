# Design

## Context

The archived change `2026-11-06-event-reactions` (ADR-0129) added REQ-599 to REQ-607. The fix for bug `beads-orch-x8a6v` (merged at `3f876a33`) changed two rules of the follow-up worker:
- `store/runs._migrated_record` marks a migrated record with a commit as `due`;
- `pipeline._version_follow_up` gives an unversioned title the lowest tag that contains its commit, and only logs a title that already carries a version.

ADR-0129 Decisions 6 and 7 were updated with the fix. The spec `openspec/specs/event-reactions/spec.md` was not, because the bug said to change it through the pipeline (`beads-orch-sum9m`). This change brings REQ-605 and REQ-606 in line with the code, the tests and the ADR.

Goals: the spec text of REQ-605 and REQ-606 says what orch does since `3f876a33`, with a scenario for each rule that a test already pins.

Non-goals:
- any code or test change;
- the remaining notifications of `beads-orch-s7a3` (see the proposal's Coverage).

## Decisions

### Decision 1: Modify REQ-605 and REQ-606 in place; keep their ids and names

Both requirements are MODIFIED with their ids and names. Every scenario of the current spec keeps its name. "Already released earlier" changes its THEN to what the code does: the earlier tag goes into an unversioned title. "Versioned title released earlier" is added for the log line that the old scenario named. REQ-606 gets "Released before the upgrade" and "Record without a commit".

Rejected: **REMOVED plus ADDED requirements with new ids.** The rule is the same rule, corrected. New ids would break the `test_req605_…` and `test_req606_…` names and the index lines in `docs/security/security-requirements.md`, with no gain.

### Decision 2: The spec follows the merged code; no behaviour changes

The modified text describes `3f876a33` exactly:
- the containment test (`_contained`, a record without a commit counts as contained);
- the order of the checks in `_version_follow_up`: earlier tag, versioned title, closed ticket;
- `due` at migration.

The note `released as v<version>` keeps its run suffix in the code. The requirement names only the prefix, to stay under the 500-character limit.

Rejected: **taking the old spec text as the contract and reverting the fix.** That brings back bug `beads-orch-x8a6v`: six follow-ups that would stay `(unreleased)` for good after an upgrade across a release.

### Decision 3: No new ADR; a dated note in ADR-0129

ADR-0129 Decisions 6 and 7 already carry the rules. The ADR gets a dated note that this change aligns REQ-605 and REQ-606. Its requirement table says they are modified by this change.

Rejected: **a new ADR.** No decision is new; a second record of the same rule would split it.

### Decision 4: `beads-orch-s7a3` stays partial

This change adds no subscriber and no event. The notifications without a domain event need new event types or a mapping from flow nodes to notifications, for example `needs-human` from a ticket's `UnitTransitioned`. That decision belongs to ADR-0119's rework and is not made here.

Rejected: **moving `needs-human` and `ready-to-merge` onto the ticket flow's `UnitTransitioned` now.** Which node and outcome map to which notification is a design decision that no ticket or ADR makes. Getting it wrong would change notification texts and order that REQ-601's "as today" rule protects.

## Invariants

No push, no branch move through anything but `merge_into`, and no hook path is touched: the change is spec text and an ADR note. The untrusted-data rules of the follow-up section (ADR-0129) are unchanged.

## Risks / Trade-offs

- **A test may disagree with the new text.** The existing tests were written for the fix, so this is not expected. If task 2.1 finds a gap, it adds the missing scenario test without changing code. If the code disagrees, that is filed as a bug.

## Migration Plan

None. No `orch.toml`, `state.json` or result-file change.
