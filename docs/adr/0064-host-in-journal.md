# ADR-0064: Journal lines record the host, and like gates share the host

Status: Accepted · Date: 2026-10-29 · Candidate `beads-orch-6qut` · Spec `openspec/changes/host-in-journal` · Amends ADR-0049 Decisions 1–6 (the gate profile includes the host and the effective workers), ADR-0045 (the machine settings gain the table `[host]`) and ADR-0022 (the journal fields `host`, `cpus`, `cpu_model`, `mem_mb`) · Builds on ADR-0046 (gate admission estimates) and ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

## Context

- **A workspace moved machines, and the journal cannot tell.** On 2026-10-28 the beads-orch workspace moved from a Core i5-1235U notebook (2 P + 8 E cores, 12 threads, WSL2, 6 GB for the podman machine) to 6 vCPUs of a Xeon Gold 6542Y in a VM with 24 GB (`beads-orch-gjwa`). Gate lines record `gate_workers` and `nice` (ADR-0049), but not the machine and not what `auto` meant. The `off` profile sets no `gate_workers`, so the gates of both machines read `workers auto, nice 0`: 12 workers before, 6 after.
- **The old journal had to be kept apart by hand.** The old `runs.jsonl` (3175 lines) could not be merged into the live journal, because merging would mix machines. It is read with `orch --config <copy with data_dir> metrics`. Its baseline (full gate median 8m10, integration 1m44, both `auto`) is not comparable with the new machine's gates.
- **Every like-gate comparison mixes machines after a move.** `journal.gate_profile` keys on `(gate_workers, nice)` only. So:
  - `orch metrics` puts gates of different hardware into one profile row and one median;
  - the test budget's wall reference `added_s` and its `noise_s` (ADR-0049 Decision 3) and the gate-debt window (Decision 4) compare a 12-thread notebook gate with a 6-vCPU VM gate and can report a regression or a gain that is only hardware;
  - the gate admission estimate (Decision 6) takes the CPU and memory needs of the other machine.
- **`orch metrics` cannot split by machine.** It has only `--since`.
- **Cores alone do not identify a machine.** The two hosts differ in CPU model, core types, memory and virtualisation, not only in the count. The user corrected this on 2026-10-28 on `beads-orch-6qut`: the host, not the core count, keys the match. Two gates are alike only on the same host; the effective worker count and `nice` still split within one host.
- **The obvious machine ids are not stable in this devcontainer.** Measured on 2026-10-29 in the current container: `/etc/machine-id` and `/var/lib/dbus/machine-id` do not exist, and the hostname is the container id (`96897809c8ff`), which a container rebuild changes. `docs/development.md` keeps `machine.toml` in the volume `beads-orch-config`, which survives a rebuild and starts empty on a new machine.
- **No saving is claimed.** The change adds journal fields, a stricter like-gate key and a metrics filter; it claims no time, process or test-count saving.

This ADR takes the candidate `beads-orch-6qut`.

Code facts the decisions rely on (`src/beads_orch/journal.py`, `gitops.py`, `agents.py`, `pool.py`, `schedule.py`, `cli.py`, `doctor.py`, `loop.py`; 2026-10-29):

- **Gate lines.** `journal.append_gate` writes `ticket`, `repo`, `stage`, `rerun_of`, `command`, `start`, `end`, `duration_s`, `outcome`, `flaky`, `scope`, `gate_workers`, `nice`, optional `rules` and `tests`, and the resource fields `peak_rss_mb` and `cpu_s` (not on reused lines). `gitops._gate_once` keeps `(act.gate_workers, act.nice or 0)` of `schedule.current()` in the thread-local `_gate_profile`; `_take_profile` hands it to `run_gate` and the release gate, which pass it to `_journal_gate`.
- **Agent lines.** `agents.py` calls `journal.append_agent` after each run; `pool.estimate` reads agent lines by kind, repo and tool and never by profile.
- **Gate profile (ADR-0049).** `journal.gate_profile(line)` returns `(gate_workers, nice)` (`Profile = tuple[int | None, int]`) or `None` for a malformed value; a line without the fields reads as `(None, 0)`. `profile_text` gives `workers <n|auto>, nice <n>` or `unknown`. Its readers:
  - `debt_window` keeps the lines with the profile of the newest counted line;
  - `test_budget` takes `like` (earlier gates with G's profile) for `added_s`, `noise_s` and `like_gates`, and stores `profile` as `{"gate_workers", "nice"}` in the `state.json` `test_budget` record; `budget_suffix` reads that record back through `gate_profile`;
  - `scope_rows` keys rows by scope and profile; `cli._scope_table` and `metrics-scope.csv` (`scope, gate_workers, nice, gates, reused, gate_s, median_s`) show it;
  - `pool.estimate(lines, work, repo, tool, profile)` prefers gate lines of `profile` and falls back to any profile; `gitops.pool_need` passes `(act.gate_workers, act.nice or 0)`;
  - `loop._gate_debt` and `gate_debt_text` name the window's profile.
- **Machine settings (ADR-0045).** `schedule.load(path)` reads `[schedule]` and `[profiles.*]`, rejects unknown keys inside them, and ignores other top-level keys. `schedule.current()` gives the active settings of `orch run`; `describe` gives the text of `orch status` and the doctor check `machine-settings`. `orch-agent` never imports `schedule` (REQ-255); `gitops` and `agents` import it lazily.
- **Readings already taken.** `pool` reads `/proc/meminfo` and `os.cpu_count()` for admission; `loop` writes `socket.gethostname()` into `orch.lock`, not into the journal.
- **This devcontainer** (measured 2026-10-29): `os.cpu_count()` and `len(os.sched_getaffinity(0))` both 6; `/proc/cpuinfo` `model name` `INTEL(R) XEON(R) GOLD 6542Y`; `MemTotal` 24615700 kB.

Goals: each journal line says on which host it ran, and each gate line how many CPUs `auto` had and what hardware it ran on; like-gate comparisons never compare gates of two hosts; `orch metrics` shows and filters by host; the host id stays the same across a container rebuild when the operator names it, and never exposes the raw machine id or hostname.

Non-goals: back-filling `host` into older lines or into the archived journal (nothing in a line says which machine wrote it); `orch metrics --until <date>` and `orch metrics --journal <file>` (named in the candidate; left to a later candidate); agent-run estimates and agent comparisons by host (ADR-0049 non-goal); remote gate backends (`beads-orch-nqhi`), which will record the host that ran the gate with the same fields; normalising times across hosts.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the reserved ids REQ-334 to REQ-337, class `spec` in the Requirement index of `docs/security/threat-model.md`; tests are named `test_req334_…` to `test_req337_…`. ADR-0064 was reserved the same way. No new `R-` id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-334 | `spec` | Journal lines record the host | `run-journal` |
| REQ-335 | `spec` | Like gates share host, effective workers and nice | `run-journal` |
| REQ-336 | `spec` | orch metrics splits by host | `run-metrics` |
| REQ-337 | `spec` | The machine settings can name the host | `office-hours` |

The existing requirements of `run-journal` ("Gate lines record the gate profile", REQ-283), `test-budget` (REQ-284 and the REQ-180 family), `gate-debt` (REQ-174), `run-metrics` and `parallel-dispatch` (REQ-266) keep their text and scenarios: they say "profile" and "like gates", which REQ-335 now defines with the host, and every scenario of them uses lines without `host`, which keep today's profile and text. Their tests pass unchanged, except assertions that list every key or column.

## Decision

### 1. The host id: a configured name, else a hash of the machine id, else of the hostname (REQ-334, REQ-337)

`schedule.host_info()` returns, once per process (cached):

1. `host`, `source`:
   - the `[host] name` of the machine settings when set: `(name, "named")`;
   - else, when `/etc/machine-id` or else `/var/lib/dbus/machine-id` is a regular file whose first line is 32 hex digits: `(h(id), "machine-id")`;
   - else, when `socket.gethostname()` returns a non-empty string: `(h(hostname), "hostname")`;
   - else `(None, "none")`;

   where `h(x)` is the first 12 hex digits of `sha256(b"beads-orch host\0" + x.encode())`. The prefix keeps the value from matching a plain hash of the machine id that another program may publish (the app-specific id systemd recommends).
2. `cpu_model`: on Linux, the value of the first `model name` line of `/proc/cpuinfo` (read line by line, at most 256 KiB), with control characters removed and cut to 100 characters; else null. No subprocess (`platform.processor()` can start `uname`).
3. `mem_mb`: on Linux, `MemTotal` of `/proc/meminfo` in MB, rounded to an integer; else null.

The name comes from the settings this process loaded (`schedule.current()` in `orch run`), else from one `load(settings_path())`; a missing or invalid file gives no name, and orch then uses the next source. Every reading error gives the next source or null, never an exception.

Rejected:

- **The raw hostname or machine id.** The hostname of a container is a random id that changes on rebuild, a hostname may name a person, and the machine id is meant to stay private.
- **A hardware fingerprint (CPU model, cores, memory).** Two machines of one model would match, and one VM resized would not; the user's correction says the host, not the hardware, keys the match.
- **A random id written to the data directory.** The data directory moves with the workspace, which is exactly the case to detect.
- **`/proc/sys/kernel/random/boot_id`.** It changes at each boot.
- **An `orch.toml` key or an environment variable `ORCH_HOST`.** `orch.toml` belongs to the workspace and moves with it; ADR-0045 already put machine-local settings into `machine.toml`, which in this devcontainer survives a rebuild. One more environment variable would be a second source for the same value.
- **Reading the name only in `orch run`.** `orch status` and `orch doctor` must show the same id the journal gets.

### 2. The fields: `host` on every line, the hardware on gate lines (REQ-334)

- `append_agent` and `append_gate` take `host` and write it on every line (null when unknown).
- `append_gate` also takes `cpus`, `cpu_model` and `mem_mb` and writes them on every gate line, the reused line and the release gate's line included.
- `cpus` is measured in `_gate_once` when the gate starts and kept in the thread-local next to the profile: `os.process_cpu_count()` where Python has it, else `len(os.sched_getaffinity(0))` where the platform has it, else `os.cpu_count()`, else null. A reused line takes `cpus` and the host fields at the time the gate was due, like `gate_workers` (ADR-0049 Decision 1).
- `cpu_model` is a string of at most 100 printable characters or null; `mem_mb` and `cpus` are integers ≥ 1 or null. Values that fail these checks are written as null.

Rejected:

- **A stored `workers` field (the effective count).** It duplicates `gate_workers` and `cpus`, and orch does not know what a gate command makes of `auto` (pytest-xdist, for example, may count physical cores). The reader derives the effective count (Decision 3) from the two facts orch knows.
- **The hardware fields on agent lines.** They repeat per run without a reader; agent estimates by host are a non-goal. `host` on agent lines is enough for the `--host` filter.
- **The worker count from the gate's test report.** Tool-specific, and the report is untrusted data.

### 3. The profile is host, effective workers and nice (REQ-335)

`gate_profile(line)` returns `(host, workers, nice)` or `None`:

- `host`: a string of 1–64 characters from letters, digits, `.`, `_` and `-`, or missing/null (`None`); any other value makes the profile `None`;
- `workers`: `gate_workers` when it is set, else `cpus`, else `None` (`auto` of an older line); `gate_workers` keeps ADR-0049's checks, and a present `cpus` must be an integer from 1 to 4096 and not a bool, else the profile is `None`;
- `nice`: as in ADR-0049.

`Profile` becomes `tuple[str | None, int | None, int]`. `None` equals no profile, including another `None` (ADR-0049 Decision 2). So:

- lines without `host` (an older orch) match only each other, with the same keys as before;
- a gate with `gate_workers = 6` and an `auto` gate with `cpus` 6 on the same host are alike;
- an `auto` gate before and after a VM resize from 6 to 8 CPUs are not.

`profile_text(p)` gives `workers <n|auto>, nice <n>` and appends `, host <h>` when the host is known; `unknown` for `None`. A line without the new fields keeps today's text `workers auto, nice 0`, so every existing scenario and message stays the same.

Rejected:

- **Matching on host only.** `nice` and `gate_workers` still change the timing on one host (ADR-0049).
- **Matching on `gate_workers` as asked, with host.** On one host `cpus` can change (VM resize, CPU affinity); the effective count catches it.
- **Treating a line without host as a line of this host.** That is the mix being fixed; the live journal of a workspace that moved may hold lines of both machines.

### 4. The readers use the new profile (REQ-335)

- **Debt window.** Unchanged code path; the newest counted line's profile now includes its host. The debt text and log line name the profile through `profile_text`.
- **Test budget.** Unchanged, with the new `like`. The stored `profile` becomes `{"host": <h|null>, "gate_workers": <effective workers|null>, "nice": <n>}`; `budget_suffix` reads it through `gate_profile`, so a stored record of ADR-0049 (no `host`) still reads as before.
- **Metrics.** `scope_rows` keys by scope and the new profile; within a scope, rows sort by host (no host first), then workers (`auto` first), then nice, `unknown` last. `metrics-scope.csv` gets the column `host` after `scope` (`scope, host, gate_workers, nice, gates, reused, gate_s, median_s`); `gate_workers` holds the profile's effective workers, empty for `auto`, and `host` is empty without one.
- **Admission estimates (ADR-0046).** `pool_need` passes `(this host, act.gate_workers or usable_cpus(), act.nice or 0)` for gates, with this host from `host_info()`. `pool.estimate` keeps ADR-0049 Decision 6: like samples where they exist, otherwise the last ten of any profile. After a move the first gates on the new host are estimated from the old host's lines, as after a profile switch today; that is better than no estimate, which would hold the gate until nothing else runs.

Rejected:

- **A third estimate level (same host, any profile).** Not measured to help; the fallback stays as ADR-0049 has it.
- **Storing the budget `profile` with `cpus` and `gate_workers` apart.** The comparison uses the effective count only; one number keeps the record readable by `gate_profile`.

### 5. `orch metrics --host` and the host table (REQ-336)

- `--host <h>` takes a host id (the pattern of Decision 3) or `unknown`, else exits 2 naming the option. It filters the lines after `--since` and before every table, the `--tests` tables included: `h` keeps the lines whose valid `host` is `h`, `unknown` the lines without a valid host. With no line left, `orch metrics` says `no journal lines for host <h>` and exits 0.
- A host table, printed after the day table and only without `--tests`: per host (`unknown` for lines without one), the `cpu_model`, `mem_mb` and `cpus` of its newest gate line (`-` without one), the first and last start, the number of agent runs and of gates. `--csv` writes `metrics-hosts.csv` with the columns `host, cpu_model, mem_mb, cpus, first, last, runs, gates`.
- The scope table gets the host column (Decision 4).
- Every printed value goes through the existing table formatting; `cpu_model` is cleaned when written (Decision 2) and again through `one_line` when printed.

Rejected:

- **Splitting the change, ticket, role, tool and day tables by host.** They are sums; the filter splits them when wanted (ADR-0049 Decision 5 kept them unsplit too).
- **`--until` and `--journal` now.** Out of scope (non-goals).

### 6. `[host] name` in the machine settings, shown by status and doctor (REQ-337)

- `schedule.load` accepts an optional top-level table `[host]` with the one key `name`: a string of 1–64 characters from letters, digits, `.`, `_` and `-`, not `unknown`. Another key, another type or value raises `ScheduleError` naming the file and `host` or `host.name`, like the other keys of ADR-0045. A file with only `[host]` loads with no window and no profile, so everything behaves as without a schedule.
- `describe` adds a line `host <id> (<named|from machine id|from hostname>)`, or `host unknown`, used by `orch status` and the doctor check `machine-settings`. Without a settings file, `orch status` and the check still show the host line; the check's result level does not change.
- A reload of a changed file at a loop pass takes the new name for lines written from then on, as a profile switch does; `host_info()` caches the readings, not the name.
- `orch-agent` still never imports `schedule` and never reads the file.

Rejected:

- **A top-level key `host = "…"`.** A table leaves room for more host settings without mixing them with the schedule's top-level tables.
- **Allowing any string.** The id goes into CSV, terminal output and the `--host` option; a narrow pattern keeps it plain.

### 7. Compatibility and record

The journal fields are additive; an older orch ignores them (`journal.read` keeps unknown keys, every reader takes known fields). The `state.json` budget `profile` gains a key; a record without it reads as before. An older orch ignores the `[host]` table, since `schedule.load` reads only `[schedule]` and `[profiles]`. Output changes: the profile text of new lines, the scope table and `metrics-scope.csv`, the new host table, and the status/doctor host line. This ADR amends ADR-0049 Decisions 1–6 (the profile includes the host and the effective workers), ADR-0045 (the `[host]` table) and ADR-0022 (the new fields).

Rejected:

- **A journal schema version.** Same reason as ADR-0049 Decision 7.

### Compatibility

- **Contract surface.** New: the journal fields `host` (agent and gate lines), `cpus`, `cpu_model` and `mem_mb` (gate lines); the `machine.toml` key `[host] name`; the option `orch metrics --host`; the CSV file `metrics-hosts.csv` and the column `host` of `metrics-scope.csv`; the key `host` of the `profile` in the `state.json` `test_budget` record. No new `orch.toml` key, result-file field, hook event, kind, label, CLI command, module of `beads_orch` or dependency. `tests/fakes/` is unchanged. One `added` fragment (written by the docs task).
- **Prompts.** No bundled prompt changes.
- **Not BREAKING.** The fields are additive, older lines read with a stated default (host unknown, today's profile and text), and an older orch ignores both the new fields and the `[host]` table. Consumers of `metrics-scope.csv` that read columns by position see the new column `host` after `scope`.

## Invariants

- **No push, tag, merge or branch move.** The change writes journal lines and reads files; it moves no ref.
- **Hooks never stop the loop.** No hook event is added or changed.
- **Journal writes never fail a gate or run (ADR-0022).** Every host reading falls back to the next source or null and never raises.
- **No `shell=True`, no subprocess.** The host readings use `/proc`, `os` and `socket` only.
- **Untrusted data.** Nothing from agent output, ticket text or a test report reaches the host fields; the machine settings are operator configuration (ADR-0045).
- **`orch-agent` never reads the machine settings** (REQ-255).

## Consequences and risks

| Risk | Treatment |
|---|---|
| **Like-gate history restarts.** After the upgrade, every new gate line has a host and no older line matches it: `like_gates` is 0, `added_s` and `noise_s` are unknown, and the debt window needs `gate_target_window` new gates before it can file. | The intended split; the first comparisons return after a few gates (three for `noise_s`). |
| **An unnamed container host splits at each rebuild.** Without `[host] name`, the hostname hash changes with the container id. | The split is safe (no false comparison) but loses history; the docs tell devcontainer users to name the host, and the Workflow follow-up does it for this workspace. |
| **Two machines given the same name** are compared as one. | The name is the operator's statement; `orch metrics` shows the CPU model and memory per host so a mismatch is visible. |
| **An agent that can write `machine.toml`** could rename the host and so restart or merge comparisons. | It changes reports and estimates only, never a merge or an approval; same band as ADR-0045's settings risk (L2/I2, Accepted). |
| **Effective workers equal across `auto` and a set value.** If a gate command treats `auto` differently from the CPU count, two different runs are called alike. | Accepted; the alternative needs tool knowledge orch does not have. |
| **A forged or hand-edited line** with another `host` or `cpus` joins a comparison. | The pattern and range checks of `gate_profile`; a malformed value matches no profile. |

Positive consequences: a workspace that moves machines keeps one journal whose comparisons never mix hardware; `orch metrics` shows which machine ran what; an operator can keep one host id across container rebuilds.

Security (the threat-model assessment is a separate ticket of the security architect): a section "Host-in-journal assessment (ADR-0064)" with STRIDE rows HJ1 (**I**: the journal or `orch status` exposes the machine id or the hostname; only a prefixed SHA-256 cut to 12 hex digits or the operator's chosen name is written or shown), HJ2 (**T**: a forged line with another `host` or `cpus` joins a comparison; `gate_profile` checks), HJ3 (**T**: `/proc/cpuinfo`, the host name or a journal value carries control characters into the terminal or a CSV; cleaning, the host pattern, `one_line`), HJ4 (**D**: a huge `/proc/cpuinfo` or a blocking file slows every journal write; one bounded, line-by-line read per process, cached, errors give null) and HJ5 (**T, E**: an agent that can write `machine.toml` renames the host; reports and estimates only, ADR-0045 band). No new `R-` id. This ADR names REQ-334..REQ-337; it does not implement them.

## Implementation guidance

The tickets are the tasks of `openspec/changes/host-in-journal/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/decisions.md`, `docs/security/threat-model.md` | `tests/unit/test_req_index.py` and the doc checks |
| 2.1 | 1, 6 | `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py`, `tests/unit/test_host_info.py` (new) | `test_req337_host_table`, `test_req334_host_id`, `test_req334_hardware_readings`, `test_req337_describe` |
| 3.1 | 2 | `src/beads_orch/journal.py`, `gitops.py`, `agents.py`, `tests/unit/test_journal.py`, `tests/integration/test_req_gate_journal.py` | `test_req334_line_fields`, `test_req334_older_line`, `test_req334_gate_line_host` |
| 4.1 | 3, 4 | `src/beads_orch/journal.py`, `gitops.py`, `pool.py`, `tests/unit/test_journal.py`, `tests/unit/test_pool.py`, `tests/unit/test_metrics_tests.py`, `tests/integration/test_gate_debt.py`, `tests/integration/test_req_gate_profile_forged.py` | `test_req335_profile`, `test_req335_budget_move`, `test_req335_debt_window_upgrade`, `test_req335_older_lines_unchanged`, `test_req335_estimate_host`, the forged cases |
| 5.1 | 5 | `src/beads_orch/journal.py`, `cli.py`, `tests/unit/test_journal.py`, `tests/integration/test_logs_metrics.py`, `tests/unit/test_cli_help.py` | `test_req336_host_rows`, `test_req336_scope_rows_per_host`, `test_req336_metrics_host` |
| 5.2 | 6 | `src/beads_orch/cli.py`, `doctor.py`, `tests/integration/test_doctor_checks.py`, `tests/unit/test_schedule.py` | `test_req337_status_host`, `test_req337_doctor_host` |
| 6.1 | all | `docs/run-statistics.md`, `docs/architecture.md`, `docs/development.md`, `changelog.d/+host-in-journal.added.md` | existing doc tests, `tests/integration/test_extending.py`, towncrier draft |
| 7.1 | all | fixes only | full gate, `openspec validate host-in-journal --strict` |

```python
# schedule.py
HOST_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")   # the host pattern of Decisions 3 and 6

@dataclass(frozen=True)
class Settings:
    ...                       # ADR-0045 fields unchanged
    host_name: str | None = None

@dataclass(frozen=True)
class HostInfo:
    host: str | None          # named, or 12 hex digits of the prefixed SHA-256, or None
    source: str               # "named" | "machine-id" | "hostname" | "none"
    cpu_model: str | None     # cleaned, at most 100 characters
    mem_mb: int | None

def host_info() -> HostInfo: ...      # readings cached per process; the name is not cached
def usable_cpus() -> int | None: ...  # process_cpu_count, sched_getaffinity, cpu_count, None

# journal.py
Profile = tuple[str | None, int | None, int]   # (host, effective workers, nice)
def gate_profile(line: dict) -> Profile | None: ...
def profile_text(p: Profile | None) -> str: ...   # "workers 6, nice 0, host b" / "workers auto, nice 0" / "unknown"
def append_agent(..., host: str | None) -> None: ...
def append_gate(..., host: str | None, cpus: int | None,
                cpu_model: str | None, mem_mb: int | None) -> None: ...
def host_rows(lines: list[dict]) -> list[dict]: ...   # one row per host, "unknown" for none
```

- `host_info()` uses no subprocess; `/proc/cpuinfo` is read line by line up to 256 KiB, the machine id files only when regular; every `OSError`, `UnicodeDecodeError` or malformed value moves to the next source or null.
- Error paths: an invalid `[host]` table raises `ScheduleError` naming the file and `host` or `host.name` (handled like ADR-0045's other settings errors: exit 2 at `orch run` start, the last valid settings kept on a reload, the `invalid` line in `orch status`); for `host_info()` an invalid file only means no name; an invalid `--host` exits 2 naming `--host`; an empty filter result prints `no journal lines for host <h>` and exits 0.
- Mark tasks 2.1 (reads host files), 3.1 (changes the gate's journal path) and 4.1 (changes gate admission and the budget comparison) `security-sensitive`.
- No new e2e test; `tests/fakes/` does not change; no existing test changes its expectations except assertions that list every key of a gate line or of the budget `profile` record, or every column of `metrics-scope.csv`; none is weakened.

## Migration

- Nothing to change in `orch.toml`. Existing journals stay readable; their lines read as `host` unknown.
- Optional: set `[host] name` in `machine.toml` on a machine whose hostname is not stable (containers).
- An archived journal from another machine (like the 3175-line one of `beads-orch-gjwa`) has no `host` and still must not be merged into a live journal that holds lines without `host`.

For this repo (`tasks.md` "Workflow follow-up"): after the release that ships the host fields, set `[host] name` in this machine's `machine.toml` (the volume `beads-orch-config`) and check with `orch status` that the host line says `named`; after the third full merge gate on the named host, check that a test budget line shows `host <name>` and `like_gates` of at least 3.
