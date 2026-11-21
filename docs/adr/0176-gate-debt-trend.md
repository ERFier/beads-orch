# ADR-0176: A rising gate median files the gate-debt candidate; the debt module owns its detectors' features

Status: Accepted · Date: 2026-11-13
Amends: ADR-0028 D6; ADR-0166 D1
Supersedes: none

Candidate `beads-orch-vkyf` (coverage: partial) · Ticket `beads-orch-x7qd5.3` · Spec `openspec/changes/debt-gate-test-migration` · Capability `gate-debt` (ADDED REQ-752, REQ-753; MODIFIED "A gate target is configured per repo" and "orch files one ticket when the gate exceeds its target") · Builds on [ADR-0166](0166-debt-framework.md) (debt framework), [ADR-0049](0049-gate-profile-journal.md) (gate profile) and [ADR-0164](0164-architecture-review.md) (REQ-697, the review request of a new gate-debt candidate).

What changes in the amended decisions:

- **ADR-0028 D6:** a gate-debt finding is also filed, opt-in, when the median rises by more than a set percentage while it is still at most the target.
- **ADR-0166 D1:** the gate-debt and test-debt detectors' features are registered by the debt application component, and the measurement helpers it calls are public parts of the journal component.

## Context

**A rising gate is caught only after it crosses the target (user input 2026-11-06).** While analysing why no role caught the architecture debt behind ADR-0119, the user asked for the trend to be detected as well as the threshold. The median full merge gate rose from about 460 s on 2026-10-29 to 738 s on 2026-11-01. A median that rises over a window is a debt signal before the target is crossed, and the filed ticket has to name it as a structural signal for the architecture review, which already gets a request for each new gate-debt candidate (REQ-697).

**Small fixes do not reach an aggregate target (user direction 2026-11-03).** Four gate-time tickets trimmed about 30 s while the full merge gate grew from 384 s to about 850 s. The real cause (xdist `load` scheduling) was found only by a diagnosis (`beads-orch-m63x`). So a trend finding has to be the same P1 candidate with a target, a diagnosis and a scope, never a small ticket.

**The migration to the debt framework left some things behind.** These were read at `develop` ca4a7680 on 2026-11-13. Both detectors run on the framework of ADR-0166 and file only through its one filing path. This repo has no open legacy gate-debt ticket. But the `gate-debt` and `test-budget` features are still registered in the loop and gitops components, which no longer implement them. The `gate-debt` summary and both workspace templates still say "one gate-debt ticket", although the detector files a candidate and `gate_debt_role` is ignored. The debt component also reads the test-debt reference gates through a private name of the journal component.

**Coverage of `beads-orch-vkyf`: partial.** Removing the legacy gate-debt compatibility stays for a later change: the tester's `## Gate debt` mode and the reviewer's clause for it, the lookup of an open unkeyed gate-debt ticket, the ignored key `gate_debt_role`, and the unread state sections `gate_debt` and `flaky_debt`. It has to wait until no workspace holds an open legacy gate-debt ticket. The new detectors, scheduling, metrics and packaging of the split parent `beads-orch-15og` are candidates of their own.

**No saving is claimed.** The change adds a signal and moves registrations. It does not make a gate faster.

## Decision

The capability `gate-debt` gains REQ-752 (a rising median files the gate-debt candidate before the target is crossed) and REQ-753 (the candidate names the trend). Its requirements "A gate target is configured per repo" (adds `gate_trend_pct`) and "orch files one ticket when the gate exceeds its target" (a median at most the target files nothing unless the trend of REQ-752 counts) are MODIFIED.

1. **The trend compares two adjacent windows of the same profile.** The newest window is the existing debt window. The previous window is the `gate_target_window` gates of the same gate profile (ADR-0049) directly before it, under the same filters: stage `merge`, scope `full`, outcome `passed`, a valid duration, and a start after the recorded filing time. The rise is the relative change of the median in percent. It is undefined when either window is short or the previous median is 0. Both windows start after the last filing, so a trend refiles only after twice `gate_target_window` new full merge gates.
   *Rejected:* a regression slope over time. It needs a time unit, idle days and bursts of merges move it, and it would be a second way of reading the same gates. *Rejected:* a fixed baseline (the first window ever, or the window at the last filing). It goes stale after a profile change and compares gates of different suites.
2. **Opt-in by `gate_trend_pct`, only together with a target.** This is a new per-repo key: an integer from 1 to 1000, unset by default. When it is unset, nothing changes. The trend is checked only when `gate_target_s` is set, because the candidate's target line and scope are built from the target. Setting the key without a target loads, and `orch doctor` warns that it has no effect. A wrong type or a value out of range fails config load, naming the repo and the key. The key is additive (ADR-0174 D1): existing workspaces need no migration.
   *Rejected:* a built-in default percentage. Every workspace with a target would get candidates it never asked for. *Rejected:* failing config load without a target. A workspace that turns its target off for a while would have to remove a second key.
3. **A trend finding is the gate-debt candidate, not a second detector.** It is a finding of the existing `gate-debt` detector with the same group, orch-key `gate-debt:<db>`, title `Reduce gate time of <db>`, cap 1, labels `openspec-candidate` and `gate-debt`, and priority 1. The threshold is checked first, and the trend only when the median is at most the target. So a repo still has at most one open gate-debt candidate, an open one is reused (REQ-717), and a new filing requests an architecture review through the existing path (REQ-697). Its measured value is the newest median, its target is `gate_target_s`, and its rank is the rise.
   *Rejected:* a separate detector or label `gate-trend`. It would file a second candidate about the same gate under a second key, the duplication the framework removed. *Rejected:* only requesting an architecture review. The user asked for a filed ticket that names the signal, and ranking needs a candidate to size the work.
4. **The text names the rise; the data carries both medians.** Whenever a full previous window exists, the candidate's escaped data block gets `trend`, for threshold and trend findings alike. It holds the previous median, the median, the rise in percent (whole numbers, possibly negative) and the window size. Without a previous window there is no `trend` key. A trend finding's target line names the target, the measured median, the rise, the previous median, the window and `gate_trend_pct`. Its diagnosis starts with one fixed sentence that names the rise as a structural signal for the architecture review, followed by today's diagnosis steps and scope unchanged.
   *Rejected:* a different title for trend findings. The orch-key already makes it one ticket, and a second title would split searches and the debt metrics only by text.
5. **The debt component registers the gate-debt and test-budget features.** Both feature registrations move from the loop and gitops components into the debt application component, following the project rule that a feature is registered by the component that implements it. Names, `since`, docs, `default_on` and the existing tunes stay. `gate-debt` adds `gate_trend_pct` to its tunes, and its summary says it files a candidate. The template comments say "candidate", say that `gate_debt_role` is ignored, and give `gate_trend_pct` as a commented example. This amends ADR-0166 D1, which left the registrations with the old modules.
   *Rejected:* leaving the registrations where they are. The feature map would keep pointing readers at components that no longer implement the checks.
6. **The journal's reference-gate selection is public.** The debt component calls the journal component's test-budget reference-gate selection, which becomes a public name with the same signature and result. No alias is kept, because the name is internal to orch.
   *Rejected:* copying the selection into the debt component. That would be a second implementation of the reference-gate choice the test budget depends on.
7. **Invariants hold.** The change adds no push, tag or branch move: it reads the journal and files through the framework's one filing path. The trend runs inside the gate-debt detector, under the framework's per-detector, per-repo error wrapper, so it can never stop the loop (REQ-719). A malformed journal line is skipped by today's filters. The detector reads only the journal and the configuration (REQ-713), and the trend is numbers orch computed. No journal string enters a description line: journal values reach the text only in the escaped data block (REQ-715).

No state field, journal field, CLI command, result-file field, hook event, label or dependency is added. The new security requirements REQ-752 and REQ-753 are of class `spec`, and no risk or STRIDE row is added: the data path is the one of ADR-0166.

## Consequences and risks

- A workspace with a target can learn about a rising gate before the gate crosses it, without a second ticket or label. The architecture review gets the signal through the review request it already has.
- **Noise.** A noisy gate (other gates overlapping) can show a rise that is not structural. The data block already carries utilisation and alone counts (ADR-0166 D6, REQ-721), and the diagnosis checks them first. The opt-in percentage lets a workspace set a margin above its noise.
- **Latency.** Two windows need twice the gates, so a trend appears later than a threshold with the same window. A workspace can lower `gate_target_window`.
- **Visible change.** Moving the feature registrations changes only the `gate-debt` summary for users. The mechanism-guide check keeps the docs and tunes mapping honest.
- **Data block.** A threshold finding's data block gains `trend` when a previous window exists. The block is read by people and agents, not parsed by orch, so this is additive.

## Implementation notes (2026-11-13)

- `platform/journal.py`: `debt_windows(lines, repo, after, size) -> tuple[list[dict], list[dict]]` returns `(previous, newest)`, with `previous` empty when fewer than `2 * size` matching gates of the newest profile exist. `debt_window` keeps its signature and result. `_budget_pick` is renamed `budget_pick`, and its journal callers use the new name.
- `services/debt.py`: pure `trend(prev: list[float], new: list[float]) -> float | None` returns the rise in percent, or `None` when either list is short or the previous median is 0.
- `app/debt.py`: `_detect_gate_debt` checks the threshold first, then the trend when `gate_trend_pct` is set. `gate_debt_text` adds `trend` to the JSON block, plus the trend `Target:` line and the fixed first diagnosis sentence for a trend finding. The `Feature("gate-debt", …)` registration moves here from `app/loop/common.py` and `Feature("test-budget", …)` from `app/gitops.py`. `app/debt.py` is already in `hooks.BUILTIN_FEATURE_MODULES`. `budget_pick` replaces `journal._budget_pick`.
- `platform/confkeys.py` and `platform/config.py`: the key `repos.*.gate_trend_pct`, an integer from 1 to 1000. `app/doctor.py`: a warning when it is set without `gate_target_s`.
- `templates/orch.toml` and `templates/orch-workspace.toml`: the comments of Decision 5.
- Tests: unit tests for `trend`, `debt_windows`, the key and the text; integration tests in `tests/integration/test_gate_debt.py` for filing, reuse and the review request (`test_req752_…`, `test_req753_…`).
- Docs: `docs/guide/how/gate-debt.md`, `docs/guide/how/debt.md`, the configuration and label references, `docs/architecture.md`, and a changelog fragment.
