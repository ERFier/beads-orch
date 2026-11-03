# mechanism-guide Specification

## Purpose
TBD - created by archiving change docs-guide. Update Purpose after archive.

## Requirements

### Requirement: One short guide page per mechanism
The docs SHALL have a folder `docs/guide/how/` with one page per user-visible mechanism (REQ-494). Each page SHALL start with a `#` title and a line `Features:` naming its features in backticks, SHALL have the headings `What it does`, `When it acts`, `What you see`, `What you can decide` and `Details` in this order, SHALL be at most 4 096 bytes, and SHALL link under `Details` to an ADR or capability spec.

#### Scenario: Gate debt page
- **WHEN** a reader opens `docs/guide/how/gate-debt.md`
- **THEN** it names the feature `gate-debt`, says in plain words when orch files gate-debt work, what the reader sees of it and which keys tune it, links `gate_target_s` to `docs/reference/configuration.md`, and links an ADR or the `gate-debt` spec

#### Scenario: Page too long
- **WHEN** a page under `docs/guide/how/` is 4 097 bytes
- **THEN** the guide check fails and names the page and its size

#### Scenario: Missing heading
- **WHEN** a page has no `## What you can decide` heading, or has the five headings in another order
- **THEN** the guide check fails and names the page and the heading

### Requirement: Every built-in feature has a guide page and every page names a feature
A unit test SHALL take the features of `hooks.builtin_features()` and the pages of `docs/guide/how/` and fail when a feature's `docs` pointer does not start with an existing page of that folder, when that page's `Features:` line does not name the feature, when a page names no feature, or when a page names a feature that is not registered (REQ-495). Every failure SHALL name the feature or page.

#### Scenario: Feature without a page
- **WHEN** a module registers the built-in feature `flaky-tests` with `docs` `docs/guide/how/flaky-tests.md` and that file does not exist
- **THEN** the check fails naming `flaky-tests` and the missing page

#### Scenario: Orphan page
- **WHEN** `docs/guide/how/old.md` exists and its `Features:` line names `retired-thing`, which no module registers
- **THEN** the check fails naming `old.md` and `retired-thing`

#### Scenario: Page that does not name its feature
- **WHEN** the feature `expedite` points to `docs/guide/how/dispatch-order.md` and that page's `Features:` line lists only `parallel-dispatch`
- **THEN** the check fails naming `expedite` and `dispatch-order.md`

#### Scenario: Shared page
- **WHEN** `docs/guide/how/change-pipeline.md` names `change-pipeline` and `follow-up` and both features point to it
- **THEN** the check passes for both

### Requirement: Every command, key and role prompt belongs to a feature
The same check SHALL fail when a public top-level command, a path of the configuration catalog or a bundled prompt with a non-empty first line belongs to no built-in feature and is not on the test's exemption list, or when a feature lists a tuned key, command or prompt that does not exist (REQ-496). A key SHALL belong to a feature when one of its `keys` or `tunes` equals it or is a prefix of it at a dot boundary. A stale exemption SHALL fail.

#### Scenario: New command without a feature
- **WHEN** a ticket adds a public command `orch prune` and no feature lists `prune`
- **THEN** the check fails naming `prune`

#### Scenario: Key covered by a prefix
- **WHEN** the feature `change-pipeline` has the key `repos.*.pipeline` and the catalog has `repos.*.pipeline.steps`
- **THEN** `repos.*.pipeline.steps` belongs to `change-pipeline` and the check does not name it

#### Scenario: Unknown tuned key
- **WHEN** a feature lists `repos.*.gate_retries` in `tunes` and the catalog has no such path
- **THEN** the check fails naming the feature and `repos.*.gate_retries`

#### Scenario: Input fragment
- **WHEN** the first line of the bundled `spec-delta.md` is empty
- **THEN** the check does not require a feature for it

#### Scenario: Stale exemption
- **WHEN** the exemption list names the command `init` and a feature lists `init` in `commands`
- **THEN** the check fails naming `init` as a stale exemption, and an exemption without a reason fails too

### Requirement: Changes keep the guide current
The bundled `proposer.md` and `planner.md` SHALL each state, below their first line, that a change which adds or changes a user-visible mechanism adds or updates its page in `docs/guide/how/` and its feature registration (`docs`, `tunes`, `commands`, `prompts`) in the same change, and that a new mechanism is registered as a new feature (REQ-497). The first line of both prompts SHALL stay unchanged.

#### Scenario: Rendered proposer prompt
- **WHEN** the proposer prompt is rendered for a batch
- **THEN** it contains the rule naming `docs/guide/how/` and the feature registration

#### Scenario: Rendered planner prompt
- **WHEN** the planner prompt is rendered for a change
- **THEN** it contains the same rule, and its first line equals the first line before this change

#### Scenario: Fake agent still recognises the roles
- **WHEN** the end-to-end pipeline flow runs with the fake agent
- **THEN** the proposer and planner runs are recognised as before
