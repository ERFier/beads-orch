## ADDED Requirements

### Requirement: A freed change slot requests one ranking
REQ-767: In a single-intake repo each unit leaving the in-flight set (record `done`, or change ticket or epic closed) SHALL add one entry to `candidates.freed`, as SHALL each free slot without an entry at `orch run` start, and a free slot whose last ranking gave `propose` nothing when a new candidate or bug of the repo appears. With no open ranking ticket, orch SHALL create one per entry, oldest first, trigger `slot freed in <db>: <unit>`.

#### Scenario: Change merged
- **WHEN** repo `app` has single intake and change `y` merges, so its record is `done`
- **THEN** exactly one ranking ticket is created with the trigger `slot freed in app: y`

#### Scenario: Mini change finished
- **WHEN** repo `app` has single intake and mini change `replan/app-7` is `done`
- **THEN** exactly one ranking ticket is created with the trigger `slot freed in app: replan-app-7`

#### Scenario: Two merges while a ranking is open
- **WHEN** a ranking ticket is open and changes `y` and `z` of repo `app` merge
- **THEN** no second ticket is created while it is open, and after it closes one ticket each is created for `y` and then `z`

#### Scenario: Unfilled slot gets new input
- **WHEN** the last ranking left the free slot of `app` without a batch to take, and bug `app-12` is filed
- **THEN** one ranking ticket is created, and no further one until a slot frees or another new candidate or bug appears

#### Scenario: No ranking on pin, expedite or time
- **WHEN** the user pins candidate `c-2`, expedites candidate `c-1`, and hours pass without a unit leaving the in-flight set
- **THEN** no ranking ticket is created

### Requirement: every_h is refused
REQ-770: A `[candidates]` table that sets `every_h`, with any value, SHALL NOT load, with the error `orch.toml: [candidates] every_h was removed; delete it (rankings run when a change slot frees, ADR-0187)`: `orch run` exits 2 at start, and a reload keeps the previous configuration. The configuration catalog SHALL NOT list the key. `[repos.<db>] bd_gc` keeps its own `every_h`.

#### Scenario: Old configuration
- **WHEN** `[candidates]` sets `every_h = 24`
- **THEN** `orch run` exits 2 with the error naming `every_h` and `delete it`

#### Scenario: Reload
- **WHEN** `orch run` runs and `every_h = 12` is added to `[candidates]`
- **THEN** the reload fails with the same error and the previous configuration stays

#### Scenario: bd_gc keeps its key
- **WHEN** `[repos.app] bd_gc = { every_h = 24 }` and `[candidates]` does not set `every_h`
- **THEN** the configuration loads

## MODIFIED Requirements

### Requirement: Triggers
`orch candidates rank` SHALL create a ranking ticket for the `rank` role. For a repo without single intake, with `[candidates] on_change_merged = true`, a change merge into the base branch SHALL create one. In a single-intake repo only freed slots SHALL create one (REQ-767). No expedite mark, pin or clock SHALL create one. A ranking ticket SHALL NOT be created while another is open.

#### Scenario: Change merged
- **WHEN** repo `lib` has no single intake, `on_change_merged = true` and a change is merged into `develop`
- **THEN** one ranking ticket is created

#### Scenario: No duplicate
- **WHEN** a ranking ticket is open and the user runs `orch candidates rank`
- **THEN** no second ticket is created and the command names the open one

#### Scenario: Expedite without other triggers
- **WHEN** `on_change_merged = false` and the user expedites open candidate `c-1`, which no stored batch holds
- **THEN** no ranking ticket is created, and `orch expedite` prints no ranking note

## REMOVED Requirements

### Requirement: An unranked expedited or pinned candidate requests a ranking once
**Reason**: The human decided (2026-11-22) that rankings run only when a slot frees, and that expedite needs no ranking: an expedited unit is proposed by the expedited run (REQ-769), and pins are an ordering tool without a ranking trigger.
**Migration**: None. `candidates.asked` in older state is ignored; use `orch candidates rank` for a ranking on demand.
