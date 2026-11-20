# Proposal

## Why

- **The two detectors already run on the debt framework.** The change `debt-framework` (ADR-0166, archived 2026-11-10, candidate `beads-orch-ypmp`) made gate debt and test debt detectors of one registry in `app/debt.py`: `GATE_DEBT` (`pass`, candidate, cap 1) and `TEST_DEBT` (`change-merge`, candidate, cap 1), filed only through `file_findings`, with state in `debt`. This repo has no open legacy gate-debt ticket: all 16 `Reduce gate time of beads-orch` tickets are closed (`bd list --label gate-debt --all`, 2026-11-13).
- **What the migration left behind, read at `develop` ca4a7680 on 2026-11-13:**
  - the features `gate-debt` and `test-budget` are still registered in `app/loop/common.py` and `app/gitops.py`, not in `app/debt.py`, which implements both; the `gate-debt` summary still says it "files one ticket", and both templates (`templates/orch.toml`, `templates/orch-workspace.toml`) still call it "one gate-debt ticket" and `gate_debt_role` "role of the gate-debt ticket", although it files a candidate and the key is ignored;
  - `app/debt.py` reads the test-debt reference gates through the private `journal._budget_pick`, a private name used across modules.
- **A rising gate is not caught before it crosses the target (user input 2026-11-06).** In the analysis of why no role caught the architecture debt behind ADR-0119, the user asked to detect the trend as well as the threshold: the median full merge gate rose from about 460 s on 2026-10-29 to 738 s on 2026-11-01, and a rising median over a window is a debt signal before the target is crossed. The filed ticket must name it as a structural signal for the architecture review (capability `architecture-review` from `beads-orch-uavf1`, which already gets a review request whenever a new gate-debt candidate is filed, REQ-697).
- **Small fixes do not reach an aggregate target (user direction 2026-11-03).** Four gate-time tickets trimmed about 30 s while the full merge gate grew from 384 s to about 850 s; the real cause (xdist `load` scheduling) was found only by a diagnosis (`beads-orch-m63x`). So a trend finding is filed as the same P1 gate-debt candidate with a target, a diagnosis and a scope, never as a small ticket.

No saving is claimed: the change adds a signal and moves registrations; it does not make a gate faster.

Candidates: beads-orch-vkyf

Coverage: beads-orch-vkyf partial: removing the legacy gate-debt compatibility (the tester's `## Gate debt` mode and the reviewer's clause for it, the lookup of an open unkeyed gate-debt ticket, the ignored key `gate_debt_role` and the unread state sections `gate_debt` and `flaky_debt`) remains until no workspace holds an open legacy gate-debt ticket; the new detectors, scheduling, metrics and packaging of the split parent `beads-orch-15og` are their own candidates

## What Changes

- **A gate-time trend (REQ-752).** With `gate_target_s` and the new per-repo key `gate_trend_pct` set, the gate-debt detector also compares the median of its window with the median of the window before it (same gate profile, both after the last filing). When the median is still at most the target but rose by more than `gate_trend_pct` percent, it files the gate-debt candidate under the same orch-key `gate-debt:<db>`, so there is still at most one open gate-debt candidate per repo. Filing it requests an architecture review as every new gate-debt candidate does (REQ-697).
- **The candidate names the trend (REQ-753).** Whenever a previous window exists, the candidate's escaped JSON block gets `trend` (both medians, the rise in percent, the window size). A trend finding's `Target:` line names the target, the measured median and the rise with its key, and its diagnosis starts by naming the rise as a structural signal for the architecture review.
- **The debt module owns both features.** The `gate-debt` and `test-budget` feature registrations move to `app/debt.py`, with `gate-debt` listing `gate_trend_pct` and a summary that says it files a candidate; the template comments say "candidate" and that `gate_debt_role` is ignored.
- **No private cross-module read.** `journal._budget_pick` becomes the public `journal.budget_pick`, used by `app/debt.py`.
- **Docs.** ADR-0176, `docs/guide/how/gate-debt.md` and `debt.md`, the configuration and label references, `docs/architecture.md`, and a changelog fragment.

New:
- `orch.toml` key, per repo: `gate_trend_pct` (integer 1 to 1000; unset: trend off);
- the `trend` object in the gate-debt candidate's data block.

Changed: none of existing behaviour without `gate_trend_pct`; the threshold finding's data block gains `trend` when a previous window exists.

No state field, journal field, CLI command, result-file field, hook event, label or dependency is added.

Out of scope:
- Removing the legacy gate-debt compatibility (Coverage line): other workspaces may still hold an open `role:` gate-debt ticket that the tester's `## Gate debt` mode serves; removing it needs its own migration.
- A trend for the test budget or flaky debt; a time-based (per day) trend; a separate `gate-trend` label or detector.
- New detectors, a scheduled trigger, the needs-human digest route, debt metrics beyond filings, packaging for other repos.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `gate-debt`:
  - MODIFIED "A gate target is configured per repo": adds `gate_trend_pct`.
  - MODIFIED "orch files one ticket when the gate exceeds its target": a median at most the target files nothing unless the trend of REQ-752 counts.
  - ADDED REQ-752: a rising gate median files the gate-debt candidate before the target is crossed.
  - ADDED REQ-753: the gate-debt candidate names the trend.

## Impact

- **Code:** `app/debt.py` (the trend in `_detect_gate_debt` and `gate_debt_text`, the two feature registrations), `services/debt.py` (a pure `trend` helper), `platform/journal.py` (a previous-window helper next to `debt_window`; `budget_pick` public), `platform/confkeys.py` and `platform/config.py` (the key), `app/doctor.py` (a warning), `app/loop/common.py` and `app/gitops.py` (registrations removed), both templates.
- **Tests:** unit tests for the trend helper, the window helper, the key and the text; integration tests in `tests/integration/test_gate_debt.py` for filing, reuse and the review request. Existing gate-debt and test-budget tests keep what they check.
- **Invariants:** no push, no tag, no branch move. The detector still runs under the framework's error wrapper (REQ-719) and reads only the journal and the config (REQ-713); the trend data reaches ticket text only as escaped JSON and numbers orch computed.
