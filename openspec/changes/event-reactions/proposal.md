# Proposal

## Why

- **The spec text of REQ-605 and REQ-606 is stale (bug `beads-orch-sum9m`).** The v0.55.0 release ran on 2026-11-06 at 16:56:37 under 0.54.1, and the dispatcher restarted at 17:05:15 on the new code. At the start it logged `follow-up: migrated 6 records`. The migration had set `due=False`, and no `released` event for v0.55.0 ever reached the new subscriber. So six follow-ups (`00k8e`, `08c8k`, `3wkop`, `f1b2x`, `26msu`, `6ow32`) would have stayed `(unreleased)`, and the next release would have logged them `already released in v0.55.0, not versioned` and dropped them (bug `beads-orch-x8a6v`). The supervisor retitled them by hand.
- **The fix is merged; the spec is not.** `beads-orch-x8a6v` merged into `develop` at `3f876a33`. Since then:
  - a migrated record with a commit is due, and the next pass versions it with the lowest tag containing that commit (`store/runs._migrated_record`);
  - an unversioned title takes the earlier tag that contains its commit, and a title that already carries a version is only logged (`pipeline._version_follow_up`).
- ADR-0129 Decisions 6 and 7 already say this, and tests pin it (`tests/integration/test_pipeline_follow_up.py`: `test_req605_already_released_earlier`, `test_req605_versioned_title_released_earlier`, `test_req606_records_moved`, `test_req606_released_before_the_upgrade`, `test_req606_record_without_commit_is_versioned_by_the_next_release`).
- Still, `openspec/specs/event-reactions/spec.md` says the opposite. Its scenario "Already released earlier" only logs and drops, and REQ-606 says "no commit counts as contained" without the `due` rule. The bug asks for the fix through the pipeline, not by a hand edit of `openspec/specs`.
- **Candidate `beads-orch-s7a3` is in the batch again.** The archived change `2026-11-06-event-reactions` (ADR-0129) covered it partially. The 17 notifications that report no domain event still call `notify.event` inline. Q1 (`beads-orch-491p`) and F2 (`beads-orch-r28a`) are done. But the question router still notifies inline (`app/questions.py`), and no event carries `needs-human`, `merge-blocked`, `provider-paused` and the others. Moving them needs new events and a mapping from flow nodes to notifications, and no ticket or ADR decides those. This change adds nothing for `beads-orch-s7a3`, and it stays open with the same remaining part.

**No saving is claimed.** The change only rewrites spec text to match the merged code.

Candidates: beads-orch-s7a3, beads-orch-sum9m

Coverage: beads-orch-s7a3 partial: the notifications that report no domain event (`question`, `human-task`, `needs-human`, `ready-to-merge`, `merge-blocked`, `merge-blocked-env`, `approval-void`, `provider-paused`, `provider-resumed`, `message`, `restarted`, `ranking`, `batch-chosen`, `release-started`, `pipeline-close-check`, `gate-flaky`, `flaky-debt`) keep their inline calls until a step gives them a domain event
Coverage: beads-orch-sum9m full

## What Changes

- **REQ-605 (modified).**
  - A due record whose commit the tag contains and whose title is still unversioned gets the lowest tag that contains its commit, which can be an earlier release than the one that marked it.
  - A title that already carries a version is only logged as `already released in <earlier>, not versioned`.
  - The scenario "Already released earlier" now expects the earlier tag in the title. The new scenario "Versioned title released earlier" keeps the log line.
- **REQ-606 (modified).**
  - A migrated record with a commit is due, so the next pass versions it with the lowest tag that contains the commit. A record without a commit is not due and counts as contained by the next release.
  - New scenarios: "Released before the upgrade" and "Record without a commit". "Records moved" now also expects the due mark.
- **ADR-0129.** A note that the change `event-reactions` of 2026-11-09 brings REQ-605 and REQ-606 in line with Decisions 6 and 7. The decisions are unchanged.

New: nothing. No `orch.toml` key, state field, CLI command, log line, event, notification or journal line type. The behaviour is the one already merged with `beads-orch-x8a6v`.

Out of scope:
- The remaining part of `beads-orch-s7a3` (Coverage): new domain events for questions, holds, providers and messages, and their notification subscriber. Each needs its own ADR.
- Any code change. The code and its tests already do what the modified requirements say. A test that fails against the new text is a defect of the code and is filed as a bug, not fixed here.
- REQ-599 to REQ-604 and REQ-607: unchanged.

## Capabilities

### New Capabilities

- None.

### Modified Capabilities

- `event-reactions`:
  - REQ-605 "A release versions the follow-ups it contains": an unversioned title takes the lowest containing tag, and a versioned title is only logged.
  - REQ-606 "Follow-up state migrates once and the step stays valid": a migrated record with a commit is due.

## Impact

- **Specs:** `openspec/specs/event-reactions/spec.md` at archive (REQ-605, REQ-606).
- **Docs:** `docs/adr/0129-event-reactions.md` (a dated note and the requirement table). The guide page `docs/guide/how/change-pipeline.md` already says "versioned by the next release containing the commit" and stays as it is. The index lines in `docs/security/security-requirements.md` keep their names.
- **Code and tests:** none changed. The existing `test_req605_…` and `test_req606_…` tests are the check of each scenario.
- **Invariants:** untouched (no push, no branch move, no hook path).
