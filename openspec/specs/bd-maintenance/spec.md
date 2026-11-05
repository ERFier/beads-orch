# bd-maintenance Specification

## Purpose
TBD - created by archiving change bd-maintenance. Update Purpose after archive.

## Requirements

### Requirement: Store garbage collection is opt-in per repo
`[repos.<db>.bd_gc] every_h` SHALL turn on a scheduled garbage collection of that repo's Beads store. It is an integer from 1 to 720. Without the table, orch SHALL never run `bd gc`. Any other value, or an unknown key in the table, SHALL be a configuration error that names the repo and the key: exit 2 at start, and a reload keeps the previous configuration. (REQ-563)

#### Scenario: Not configured
- **WHEN** no repo has a `bd_gc` table and `orch run --once` runs
- **THEN** the fake `bd` log holds no `gc` call

#### Scenario: Interval out of range
- **WHEN** `orch.toml` sets `[repos.app.bd_gc] every_h = 0`
- **THEN** `orch run` exits 2 with an error naming `app` and `bd_gc.every_h`

#### Scenario: Unknown key on reload
- **WHEN** a running orch reloads an `orch.toml` with `[repos.app.bd_gc] every = 24`
- **THEN** it logs an error naming `app` and `bd_gc.every` and keeps the previous configuration

### Requirement: A collection runs when due, preferring an idle repo
A collection of repo `db` SHALL be due when `bd_gc.<db>.at` is missing or at least `every_h` hours old. orch SHALL check this at the start of a loop pass, in the main thread. A due collection SHALL run when no job of `db` runs. Otherwise it SHALL wait for a later pass, until `at` is older than 2 × `every_h`, and then run anyway. orch SHALL NOT start a collection once a stop was requested. (REQ-564)

#### Scenario: First collection
- **WHEN** `[repos.app.bd_gc] every_h = 24` is set, `state.json` has no `bd_gc` and no job runs
- **THEN** the next pass runs one collection of `app` before it dispatches

#### Scenario: Not yet due
- **WHEN** `bd_gc.app.at` is 23 hours old and `every_h = 24`
- **THEN** the pass runs no collection

#### Scenario: Busy repo waits
- **WHEN** a collection of `app` is 30 hours due with `every_h = 24` and a work job of `app` runs
- **THEN** the pass runs no collection

#### Scenario: Overdue runs anyway
- **WHEN** `bd_gc.app.at` is 49 hours old with `every_h = 24` and a work job of `app` runs
- **THEN** the pass runs one collection of `app`

#### Scenario: Stopping
- **WHEN** a collection is due and a stop was requested
- **THEN** no collection starts

### Requirement: A collection has a fixed argv, a timeout and never stops the loop
A collection SHALL run exactly `bd gc --skip-decay --force` in the repo with the repo's `bd` env, under the repo's `bd` lock, with a timeout of 3600 s. orch SHALL set `bd_gc.<db>` to the start time `at` and the outcome `ok` after every attempt. A failure or a timeout SHALL log one line, `bd gc <db> failed: <reason>`, and SHALL NOT stop the loop. The next try SHALL wait a full interval. (REQ-565)

#### Scenario: Argv
- **WHEN** a collection of `app` runs
- **THEN** the fake `bd` log holds exactly one `gc` call of `app`, with argv `["gc", "--skip-decay", "--force"]`

#### Scenario: Failure
- **WHEN** `bd gc` exits 1 for `app`
- **THEN** orch logs `bd gc app failed: …`, sets `bd_gc.app.ok` false with `at` of this attempt, and the loop continues with dispatch

#### Scenario: No retry before the interval
- **WHEN** the collection of `app` failed in the previous pass
- **THEN** the next pass runs no collection of `app`

#### Scenario: No overlap with orch's own calls
- **WHEN** a worker thread calls `bd show` for `app` while its collection runs
- **THEN** the `show` starts only after `bd gc` has ended

### Requirement: Each collection writes a bd-gc journal line
Each collection SHALL append one journal line of kind `bd-gc` with `repo`, `ok`, `duration_s`, `store_before` and `store_after`, and with `reason` (at most 200 characters) only when `ok` is false. A store size SHALL be the sum of the file sizes under `<repo>/.beads` without `.beads/backup`, without following symlinks, with an unreadable file counted as 0. With the journal off, no line is written. (REQ-566)

#### Scenario: Successful collection
- **WHEN** a collection of `app` succeeds and the journal is on
- **THEN** the journal gets one `bd-gc` line with `repo` `app`, `ok` true, both sizes as integers and no `reason`

#### Scenario: Backup not counted
- **WHEN** `<repo>/.beads/backup` holds 900 bytes and the rest of `.beads` 100 bytes
- **THEN** the store size is 100

#### Scenario: Metrics unchanged
- **WHEN** the journal holds `bd-gc` and `bd-calls` lines next to agent and gate lines
- **THEN** `orch metrics` reports the same totals as without them

### Requirement: Repeated reads within a pass are served from the pass cache
Within one pass of the main loop thread, a `bd show`, `bd list` or `bd ready` of orch with the same db and argv as an earlier one in the pass SHALL return the stored output without starting `bd`, parsed anew for each caller. Any other subcommand through orch's `bd` wrapper SHALL clear that db's entries first. The cache SHALL end with the pass. Calls from other threads SHALL bypass it. Where nothing repeats, orch SHALL keep today's calls. (REQ-567)

#### Scenario: Repeated show
- **WHEN** one pass calls `issue("app", "app-1")` twice with no write in between
- **THEN** the fake `bd` log holds one `show app-1` call, and both callers get equal values

#### Scenario: Write clears
- **WHEN** a pass reads `app-1`, then calls `label_add("app", "app-1", "x")`, then reads `app-1` again
- **THEN** the fake `bd` log holds two `show app-1` calls, and the second result carries the label `x`

#### Scenario: No sharing of objects
- **WHEN** a caller changes the dict that a cached `issue` returned
- **THEN** the next cached `issue` of the same id returns the unchanged value

#### Scenario: Next pass reads again
- **WHEN** two passes each call `ready("app")`
- **THEN** the fake `bd` log holds two `ready` calls

#### Scenario: Worker thread
- **WHEN** a worker thread calls `issue("app", "app-1")` twice while a pass cache is active in the main thread
- **THEN** the fake `bd` log holds two `show app-1` calls from it

### Requirement: Checks of a write read fresh
`claim`, `claimed`, the holds check of a claim, `read_back_metadata` and `find_keyed_row` SHALL always start `bd`, even when the pass cache holds the same read. Their reads SHALL leave the cache unchanged. (REQ-568)

#### Scenario: Claim check after another instance wrote
- **WHEN** a pass has read `app-1` unclaimed, another process then claims it, and the pass calls `claimed("app", "app-1")`
- **THEN** `bd show app-1` runs again, and `claimed` reports the store's current owner

#### Scenario: Keyed lookup
- **WHEN** a pass calls `find_keyed_row` twice for the same key
- **THEN** the fake `bd` log holds two `list` calls for it

### Requirement: orch journals its own bd calls per hour
With the journal on, orch SHALL count its own `bd` calls per db: calls per subcommand, cache hits, seconds in `bd` and seconds waiting for the db's `bd` lock. Once per hour of the loop and when the loop stops, it SHALL append one line of kind `bd-calls` per db with calls since the last line, and reset the counts. With the journal off, it SHALL count nothing. (REQ-569)

#### Scenario: Hourly line
- **WHEN** the loop made 3 `show`, 1 `ready` and 2 cache hits for `app` within the hour
- **THEN** the `bd-calls` line of `app` has `calls` `{"ready": 1, "show": 3}` and `cache_hits` 2

#### Scenario: Line at stop
- **WHEN** `orch run --once` ends after `bd` calls for `app`
- **THEN** the journal holds one `bd-calls` line of `app`

#### Scenario: Journal off
- **WHEN** the journal is off
- **THEN** no `bd-calls` line is written

### Requirement: Doctor reports the Beads store size
The doctor check `bd-store` SHALL report, per repo with a `.beads` directory, the store size (REQ-566 rule) and the size of `.beads/backup`. It SHALL warn when the store is over 1 GiB and the repo has no `bd_gc` table, with a hint naming `repos.<db>.bd_gc.every_h` and `docs/guide/how/bd-maintenance.md`. Otherwise it SHALL report ok. (REQ-570)

#### Scenario: Large store without collection
- **WHEN** `app`'s store is 1.5 GiB and `app` has no `bd_gc` table
- **THEN** `bd-store` warns for `app`, and its hint names `repos.app.bd_gc.every_h`

#### Scenario: Large store with collection
- **WHEN** `app`'s store is 1.5 GiB and `[repos.app.bd_gc] every_h = 24`
- **THEN** `bd-store` reports ok for `app` with both sizes

#### Scenario: Small store
- **WHEN** `app`'s store is 20 MiB and its backup 900 MiB
- **THEN** `bd-store` reports ok for `app`, naming both sizes
