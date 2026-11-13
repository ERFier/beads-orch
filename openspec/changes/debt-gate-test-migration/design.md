# Design

Amends: ADR-0028 Decision 6 (a gate-debt finding is also filed, opt-in, when the median rises by more than a set percentage while still at most the target); ADR-0166 Decision 1 (the gate-debt and test-debt detectors' features are registered by `app/debt.py`; the measurement helpers it calls are public).

## Context

The debt framework (ADR-0166) runs the gate-debt detector after each merge pass: `journal.debt_window(lines, db, after, size)` returns the last `gate_target_window` passing full merge gates of the newest gate profile started after the recorded `filed` time, and `_detect_gate_debt` files one P1 candidate `Reduce gate time of <db>` under `gate-debt:<db>` when their median exceeds `gate_target_s`. A new filing requests an architecture review (`archreview.request_review(db, "gate-debt")`, REQ-697). The test-debt detector runs on a change merge and reads its reference gates through `journal._budget_pick`.

The migration left the `gate-debt` and `test-budget` features in the modules the checks came from and stale template comments (proposal's Why). The user asked on 2026-11-06 for a trend signal before the threshold is crossed.

Goals: an opt-in trend finding that uses the existing candidate, key, cap and review request; the trend in the candidate's data; both features owned by `app/debt.py`; no private cross-module read.

Non-goals: removing the legacy gate-debt compatibility, other trends, new detectors (proposal's Out of scope).

## Decisions

### Decision 1: The trend compares two adjacent windows of the same profile

The newest window is today's `debt_window`. The previous window is the `gate_target_window` gates of the same profile directly before it, under the same filters (stage `merge`, scope `full`, outcome `passed`, valid duration, start after the recorded `filed` time). A new journal helper `debt_windows(lines, repo, after, size)` returns both lists (the previous one empty when fewer than `2 × size` such gates exist); `debt_window` keeps its signature and result. The rise is `(median_new − median_prev) / median_prev × 100`, computed by a pure `services.debt.trend(prev, new)` that returns `None` when either list is short or the previous median is 0.

Because both windows start after the last filing, a trend refiles only after `2 × gate_target_window` new full merge gates, as the threshold refiles only after one new window.

*Rejected:* a regression slope over time. It needs a time unit, is moved by idle days and by a burst of merges, and would be a second way of reading the same gates. *Rejected:* a fixed baseline (the first window ever, or the window at the last filing). It goes stale after a profile change and compares gates of different suites.

### Decision 2: Opt-in by `gate_trend_pct`, only together with a target

`gate_trend_pct` is an integer from 1 to 1000, unset by default. Unset, the detector behaves exactly as today. The trend is checked only when `gate_target_s` is set, because the candidate's `Target:` line and scope are built from the target. Setting `gate_trend_pct` without `gate_target_s` loads (it is a valid key) and `orch doctor` warns that it has no effect. A wrong type or a value outside 1 to 1000 fails config load naming the repo and the key, like `gate_target_s`.

*Rejected:* a built-in default percentage. Every workspace with a target would start getting candidates it never asked for. *Rejected:* failing config load when the key is set without a target. A workspace that turns the target off temporarily would have to remove a second key; a doctor warning says the same without breaking the load.

### Decision 3: A trend finding is the gate-debt candidate, not a second detector

A trend finding is a `Finding` of the existing `gate-debt` detector with the same group `-`, orch-key `gate-debt:<db>`, title `Reduce gate time of <db>`, cap 1, labels `openspec-candidate` and `gate-debt`, priority 1. The threshold is checked first; only when the median is at most the target is the trend checked. So at most one open gate-debt candidate exists per repo, an open one is reused (REQ-717), and a new filing requests an architecture review through the existing call (REQ-697), which is how the review learns of the structural signal. The finding's `measured` is the newest median and `target` is `gate_target_s`; its `rank` is the rise ratio, which only matters against the cap of 1.

*Rejected:* a separate detector or label `gate-trend`. It would file a second candidate about the same gate under a second key, the duplication the debt framework removed. *Rejected:* only requesting an architecture review without filing. The user asked for a filed ticket that names the signal, and ranking needs a candidate to size the work.

### Decision 4: The text names the rise; the data carries both medians

The JSON block gets `trend` whenever `debt_windows` returns a full previous window, for threshold and trend findings alike: `{"previous_median_s": <int>, "median_s": <int>, "rise_pct": <int>, "window": <size>}`, medians and the rise rounded to whole numbers, the rise possibly negative. Without a previous window there is no `trend` key and the rest of the block is unchanged.

A trend finding's `Target:` line reads `median full merge gate <= <target> s (repos.<db>.gate_target_s); measured <median> s, up <rise> % from <previous> s over the previous <window> gates (repos.<db>.gate_trend_pct = <pct>).` Its diagnosis starts with one fixed sentence: the median rose by more than `gate_trend_pct` percent between two windows while still at most the target, which is a structural signal for the architecture review; then today's diagnosis steps follow unchanged. The scope is today's `_GATE_SCOPE`. All of it is orch text and orch-computed numbers; journal strings appear only in the escaped block (REQ-715).

*Rejected:* a different title for trend findings. The orch-key already makes it one ticket; a second title would split searches and the `orch metrics --debt` rows only by text.

### Decision 5: `app/debt.py` registers the gate-debt and test-budget features

The `Feature("gate-debt", …)` registration moves from `app/loop/common.py` and `Feature("test-budget", …)` from `app/gitops.py` into `app/debt.py`, already in `hooks.BUILTIN_FEATURE_MODULES`. Names, `since`, `docs`, `default_on` and the existing `tunes` stay; `gate-debt` adds `repos.*.gate_trend_pct` to `tunes` and its summary becomes "a gate slower than its target, or rising fast, files one candidate to speed it up". This follows the project rule that a feature is registered in the module that implements it, and `orch doctor`'s feature list is unchanged apart from the summary.

The templates' comments for `gate_target_s` say "candidate", `gate_debt_role` says "ignored since the debt framework", and `gate_trend_pct` is added as a commented example.

*Rejected:* leaving the registrations where they are. The feature map would keep pointing readers at modules that no longer implement the checks.

### Decision 6: `journal.budget_pick` is public

`app/debt.py` calls `journal._budget_pick`. It becomes `journal.budget_pick` with the same signature and result; the journal's own callers use the new name. No alias is kept: the name is internal to orch.

*Rejected:* copying the selection into `app/debt.py`. That is a second implementation of the reference-gate choice the test budget depends on.

### Decision 7: Invariants

- No push, no tag, no branch move: the change reads the journal and files through `file_findings`.
- Hooks and the loop: the trend runs inside the gate-debt detector, under the framework's per-detector, per-repo error wrapper (REQ-719); a malformed journal line is skipped by the same filters as today.
- Untrusted data: the detector reads only the journal and the config (REQ-713); the trend is numbers orch computed; no journal string enters a description line.

## Risks / Trade-offs

- A noisy gate (other gates overlapping) can show a rise that is not structural. The data block already carries `utilisation` and `alone` (REQ-721), and the diagnosis checks them first; the opt-in percentage lets a workspace set a margin above its noise.
- Two windows need twice the gates, so a trend appears later than a threshold with the same window. A workspace can lower `gate_target_window`.
- Moving the feature registrations changes nothing a user sees except the `gate-debt` summary; the mechanism-guide test checks the docs and tunes mapping.
