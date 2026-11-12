# ADR-0171: `orch status` counts and marks parked jobs; parked pool.json rows name their job

Status: Accepted · Date: 2026-11-12 · Ticket `beads-orch-feqpr` (ADR ticket `beads-orch-feqpr.5`) · Amends [ADR-0098](0098-pool-admission.md) (lifts its Non-goals "showing parked jobs separately in the `Jobs` block of `orch status`" and "a new `pool.json` shape", and its invariant "`pool.json` keeps its fields") · Builds on [ADR-0046](0046-parallel-dispatch.md) (jobs, `pool.json`), [ADR-0146](0146-release-gate-first.md) (`holds_gates`)

## Context

[ADR-0098](0098-pool-admission.md) Decision 5 lets a start that waits in admission park its job: the job gives its slot back and no longer counts against `max_parallel`. `orch status` does not show this. Its `Jobs` heading is `Jobs (max_parallel <n>, max_gates <m>):` followed by one line per `runs` entry of `state.json`, parked or not. With `max_parallel 2` an operator can see three or four job lines under a heading that names the limit 2, and cannot tell which jobs hold a slot. That confusion about the heading is the reason for ticket `beads-orch-feqpr`.

ADR-0098 kept this out on purpose. Its Non-goals exclude "showing parked jobs separately in the `Jobs` block of `orch status`" and "a new `pool.json` shape", its Invariants say "`pool.json` keeps its fields", and its Consequences say "`pool.json` keeps its shape". The first attempt of `beads-orch-feqpr` (kept at `refs/orch/replanned/beads-orch-feqpr/1`) added three keys to the parked rows of `pool.json`. Review rejected it because it contradicted that accepted ADR. This ADR makes the change a decision.

`orch status` can tell a parked job only from data that the admission thread already writes. `<data>/pool.json` is written by `Admission.write_waiting` whenever the waiting list changes. Its rows are `label, work, reason, mem_mb, cores`. Nothing in a row says whether the start is parked or which job it belongs to.

## Decision

### Decision 1: A parked row in `pool.json` names its job and the time it parked

Every row of `<data>/pool.json` keeps `label, work, reason, mem_mb, cores` in that order. The row of a **parked** start (ADR-0098 Decision 5) also gets three keys after them, in this order:

- `job`: the pool job id of the start's job, which is the same string as its key in `runs` of `state.json`; `null` when the job id is unknown;
- `parked`: `true`;
- `parked_since`: the UTC time the start parked, in the Z form `YYYY-MM-DDTHH:MM:SSZ` written by `util.utc_z` (stored timestamp decision of 2026-11-03).

A row that is not parked has none of these keys. The keys are never written as `false` or `null` placeholders on a row that is not parked.

**Compatibility.** A reader treats a row as parked only when it has `parked: true` **and** a non-empty string `job`. Any other row, including every row written by an older orch, reads as not parked. An older `orch status` ignores the new keys, because it reads only the five old ones. There is no version field.

### Decision 2: The `Jobs` heading counts counted and parked jobs

When jobs are listed, the heading is:

```
Jobs (<counted> of max_parallel <n> counted, <parked> parked; max_gates <m>):
```

- **Parked** is the number of listed jobs whose `runs` id equals the `job` of a parked `pool.json` row (Decision 1).
- **Counted** is the number of listed jobs that are not parked and whose kind is not in `pool.SLOT_FREE_KINDS`.
- `<n>` and `<m>` are the limits of the active profile, as today.

`Jobs: none` stays as it is. `orch status` reads `pool.json` once per run and derives the heading, the marks of Decision 3 and the `Waiting` lines from that one read, so they cannot disagree.

### Decision 3: A parked job line is marked

The line of a parked job ends with `, parked: <wait> since HH:MM`, after any existing `merge, merging <ticket>` part:

- `<wait>` is `waiting for <kind> gate capacity` when the row's reason is a gate-capacity refusal (`services.admission.holds_gates(reason)`: `max_gates <n> reached` or the gate CPU share). `<kind>` is the row's `work` without a trailing ` gate`, or `gate` when that is empty.
- Otherwise `<wait>` is the row's reason itself (one line, cut to 120 characters), or `waiting` when the reason is empty.
- `HH:MM` is `parked_since` in local time; `?` when `parked_since` is missing or cannot be read by `util.parse_time`.

The `Waiting` lines are unchanged; a parked start keeps its `Waiting` line.

### Decision 4: `orch status --json` prints the Jobs block as JSON

`orch status` gets a new option `--json`. With it, the command prints only the Jobs block as one JSON object (indented, one trailing newline) and nothing else:

```json
{
  "max_parallel": 2,
  "max_gates": 1,
  "counted": 2,
  "parked": 1,
  "jobs": [
    {"id": "4711-7", "kind": "ticket", "db": "app", "tid": "app-13", "merging": null,
     "started": "2026-11-12T09:21:00Z", "parked": true,
     "parked_wait": "waiting for attempt gate capacity",
     "parked_since": "2026-11-12T09:21:04+00:00"}
  ]
}
```

- `max_parallel`, `max_gates`: the active profile's limits (defaults when the schedule is unset or cannot be read).
- `counted`, `parked`: the numbers of Decision 2 (both `0` when no job runs).
- `jobs`: one object per listed job, in the order of the text form, with `id`, `kind`, `db`, `tid`, `merging`, `started` (as stored in `runs`; `null` when missing), `parked` (a boolean on every job), `parked_wait` (the `<wait>` text of Decision 3, or `null`) and `parked_since` (an ISO 8601 time from `datetime.isoformat()`, or `null` when the job is not parked or the time cannot be read).

The keys are a read-only view for scripts. `--json` writes no file and reads the same files as the text form.

## Rejected alternatives

- **A separate parked file** (for example `<data>/parked.json`): a second file written from the admission thread, which could disagree with `pool.json` between two writes, for data that belongs to the waiting row anyway.
- **A parked flag in the `runs` entries of `state.json`:** a `state.json` change, and a write to `state.json` from the admission thread, which today only writes `pool.json`. ADR-0098's invariant "`state.json` keeps `runs` as is" stays.
- **Leaving the heading unchanged and only marking parked lines:** the user's confusion was the heading, which names `max_parallel` next to more job lines than it allows.
- **A version field in `pool.json`:** the optional keys and the reader rule of Decision 1 already keep old and new files readable both ways.

## What this amends

- **[ADR-0098](0098-pool-admission.md) Non-goals:** "showing parked jobs separately in the `Jobs` block of `orch status`" and "a new `pool.json` shape" are lifted, by Decisions 2–4 and Decision 1. Its other Non-goals stay.
- **[ADR-0098](0098-pool-admission.md) Invariants and Consequences:** "`pool.json` keeps its fields" and "`pool.json` keeps its shape" now read: rows keep their five fields, and a parked row adds `job`, `parked` and `parked_since` (Decision 1). "`state.json` keeps `runs` as is" is unchanged.
- ADR-0098 Decisions 1–8 (admission, parking, slot reservation) are unchanged.

## Invariants

- `orch status` (with or without `--json`) only reads `state.json`, `pool.json` and the schedule settings; it writes nothing.
- `pool.json` is written only by orch (`Admission.write_waiting`), atomically, as today. The new keys come from the pool (job id) and the clock; no ticket text, result-file field or agent output reaches them.
- `state.json` and its `runs` entries are unchanged; no new `orch.toml` key, result-file field, hook event, kind or prompt placeholder.
- Admission, parking and scheduling behave exactly as under ADR-0098.

## Consequences and risks

- **New:** the optional `pool.json` keys `job`, `parked`, `parked_since`; the `Jobs` heading form of Decision 2; the parked mark of Decision 3; the CLI option `orch status --json`. The heading text changes, so scripts that parse the old `Jobs (max_parallel …` heading need `--json` or the new form. This is a user-visible change; the implementing ticket writes a changelog fragment.
- **Not breaking for files.** Rows written by an older orch read as not parked; an older `orch status` ignores the new keys.
- **Security.** None. `orch status` only reads files orch writes and prints them; `pool.json` is written only by orch. No subprocess, git operation, agent output or gate command is touched, so no ticket is `security-sensitive`. No new `R-` id.
- **Risk: a stale `pool.json`.** If `orch run` died, a parked row may name a job that is gone. Such a row matches no `runs` entry and marks nothing; the `Waiting` line shows it as today.
- **Migration:** none for workspaces. `orch run` rewrites `pool.json` when its list changes; older rows read as not parked. `tests/fakes/agent` and the template `orch.toml` are unchanged.

## Implementation guidance

The design of the earlier attempt (`refs/orch/replanned/beads-orch-feqpr/1`, `src/beads_orch/app/pool.py` `_waiting_row` and `src/beads_orch/app/cli/status.py` `_parked_info`, `_jobs_heading`, `_jobs_json`) follows this ADR and may be taken over. No new module.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR | this ADR; one dated amendment line in ADR-0098 | all | `tests/unit/test_docs_site.py` |
| Parked rows | `src/beads_orch/app/pool.py`: `_Start` gets `job_id: str = ""` and `parked_at: str = ""`; set both when `park()` succeeds in `Admission.admit` (`parked_at = util.utc_z()`, `job_id = current_job_id() or ""`); `Pool.current_job_id() -> str \| None` and module `current_job_id() -> str \| None` (`None` without an installed pool); `_waiting_row(s: _Start) -> dict` writes the five keys and, only when `s.parked`, `job` (`s.job_id or None`), `parked=True`, `parked_since` (`s.parked_at or None`); `write_waiting` uses it | 1 | `tests/unit/test_pool_jobs.py::test_req508_parked_start_keeps_its_pool_json_row`, `tests/unit/test_pool_jobs.py::test_req508_pool_json_marks_parked_rows_of_two_counted_jobs` |
| Status text | `src/beads_orch/app/cli/status.py`: `_parked_rows(waiting: list[dict]) -> dict[str, dict]` (only rows with `parked is True` and a non-empty string `job`); `_parked_info(jid: str, parked: dict[str, dict]) -> dict \| None` (`wait`, `since`); `_job_snapshot(s) -> dict` (one read of `pool.json`); `_job_counts(snap) -> tuple[int, int]`; `_jobs_heading(act, counted: int, parked: int) -> str`; `_job_lines(s, snap)` appends the mark | 2, 3 | `tests/unit/test_status_listing.py` (new: heading counts, `SLOT_FREE_KINDS` not counted, gate-capacity mark, other-reason mark, `?` time, an old row without the keys reads as not parked, a row with `parked: true` but no `job` reads as not parked); `tests/integration/test_req_status_text.py` (heading text updated) |
| `--json` | `src/beads_orch/app/cli/parser.py`: `status` gets `--json` (`store_true`); `status.py`: `_jobs_json(act, snap) -> dict` and an early branch in `cmd_status` that prints `json.dumps(..., indent=2)` and returns; `_schedule_limits()` gives the active limits or `schedule.Active()` on `ScheduleError` | 4 | `tests/unit/test_status_listing.py` (new: keys and types, `parked_*` `null` on a job that is not parked, nothing else printed); `tests/unit/cli_help_snapshot.json` regenerated |
| Docs | `docs/extending.md` (the `orch status` `Jobs` section: heading, parked mark, `--json`, the `pool.json` keys); a changelog fragment `+beads-orch-feqpr.changed.md` (the heading text changes) | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py` |

Error paths: an unreadable or malformed `pool.json` reads as an empty list (`pool.read_waiting`, unchanged), so no job is parked and every job counts as before; a parked row whose `job` matches no `runs` entry marks nothing; an unreadable `parked_since` gives `?` in the text and `null` in `--json`; an unreadable schedule gives the default limits. None of these tickets is `security-sensitive`.
