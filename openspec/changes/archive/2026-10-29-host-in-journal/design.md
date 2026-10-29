# Design

## Context

The decisions rely on these code facts (`src/beads_orch/journal.py`, `gitops.py`, `agents.py`, `pool.py`, `schedule.py`, `cli.py`, `doctor.py`, `loop.py`; ADR-0022, ADR-0045, ADR-0046, ADR-0049):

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
- **This devcontainer** (measured 2026-10-29): no `/etc/machine-id`, no `/var/lib/dbus/machine-id`; hostname `96897809c8ff` (the container id, new on each rebuild); `os.cpu_count()` and `len(os.sched_getaffinity(0))` both 6; `/proc/cpuinfo` `model name` `INTEL(R) XEON(R) GOLD 6542Y`; `MemTotal` 24615700 kB. `machine.toml` lives in the volume `beads-orch-config`, which survives a rebuild and starts empty on a new machine (`docs/development.md`).

Goals:
- Each journal line says on which host it ran; each gate line says how many CPUs `auto` had and what hardware it ran on.
- Like-gate comparisons never compare gates of two hosts.
- `orch metrics` shows and filters by host.
- The host id stays the same across a container rebuild when the operator names it, and never exposes the raw machine id or hostname.

Non-goals:
- Back-filling older lines; `--until` and `--journal` for `orch metrics`; agent estimates by host; normalising times across hosts; remote gate backends (`beads-orch-nqhi`).

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-334..REQ-337 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index; tests are named `test_req334_…` to `test_req337_…`. The ADR number ADR-0064 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-334 | Journal lines record the host | run-journal |
| REQ-335 | Like gates share host, effective workers and nice | run-journal |
| REQ-336 | orch metrics splits by host | run-metrics |
| REQ-337 | The machine settings can name the host | office-hours |

The existing requirements of `run-journal` ("Gate lines record the gate profile", REQ-283), `test-budget` (REQ-284 and the REQ-180 family), `gate-debt` (REQ-174), `run-metrics` and `parallel-dispatch` (REQ-266) keep their text and scenarios: they say "profile" and "like gates", which REQ-335 now defines with the host, and every scenario of them uses lines without `host`, which keep today's profile and text. Their tests pass unchanged, except assertions that list every key or column.

## Decisions

### Decision 1: The host id: a configured name, else a hash of the machine id, else of the hostname (REQ-334, REQ-337)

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

### Decision 2: The fields: `host` on every line, the hardware on gate lines (REQ-334)

- `append_agent` and `append_gate` take `host` and write it on every line (null when unknown).
- `append_gate` also takes `cpus`, `cpu_model` and `mem_mb` and writes them on every gate line, the reused line and the release gate's line included.
- `cpus` is measured in `_gate_once` when the gate starts and kept in the thread-local next to the profile: `os.process_cpu_count()` where Python has it, else `len(os.sched_getaffinity(0))` where the platform has it, else `os.cpu_count()`, else null. A reused line takes `cpus` and the host fields at the time the gate was due, like `gate_workers` (ADR-0049 Decision 1).
- `cpu_model` is a string of at most 100 printable characters or null; `mem_mb` and `cpus` are integers ≥ 1 or null.

Rejected:
- **A stored `workers` field (the effective count).** It duplicates `gate_workers` and `cpus`, and orch does not know what a gate command makes of `auto` (pytest-xdist, for example, may count physical cores). The reader derives the effective count (Decision 3) from the two facts orch knows.
- **The hardware fields on agent lines.** They repeat per run without a reader; agent estimates by host are a non-goal. `host` on agent lines is enough for the `--host` filter.
- **The worker count from the gate's test report.** Tool-specific, and the report is untrusted data.

### Decision 3: The profile is host, effective workers and nice (REQ-335)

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

### Decision 4: The readers use the new profile (REQ-335)

- **Debt window.** Unchanged code path; the newest counted line's profile now includes its host. The debt text and log line name the profile through `profile_text`.
- **Test budget.** Unchanged, with the new `like`. The stored `profile` becomes `{"host": <h|null>, "gate_workers": <effective workers|null>, "nice": <n>}`; `budget_suffix` reads it through `gate_profile`, so a stored record of ADR-0049 (no `host`) still reads as before.
- **Metrics.** `scope_rows` keys by scope and the new profile; within a scope, rows sort by host (no host first), then workers (`auto` first), then nice, `unknown` last. `metrics-scope.csv` gets the column `host` after `scope` (`scope, host, gate_workers, nice, gates, reused, gate_s, median_s`); `gate_workers` holds the profile's effective workers, empty for `auto`, and `host` is empty without one.
- **Admission estimates.** `pool_need` passes `(this host, act.gate_workers or usable_cpus(), act.nice or 0)` for gates, with this host from `host_info()`. `pool.estimate` keeps ADR-0049 Decision 6: like samples where they exist, otherwise the last ten of any profile. After a move the first gates on the new host are estimated from the old host's lines, as after a profile switch today; that is better than no estimate, which would hold the gate until nothing else runs.

Rejected:
- **A third estimate level (same host, any profile).** Not measured to help; the fallback stays as ADR-0049 has it.
- **Storing the budget `profile` with `cpus` and `gate_workers` apart.** The comparison uses the effective count only; one number keeps the record readable by `gate_profile`.

### Decision 5: `orch metrics --host` and the host table (REQ-336)

- `--host <h>` takes a host id (the pattern of Decision 3) or `unknown`, else exits 2 naming the option. It filters the lines after `--since` and before every table, the `--tests` tables included: `h` keeps the lines whose valid `host` is `h`, `unknown` the lines without a valid host. With no line left, `orch metrics` says `no journal lines for host <h>` and exits 0.
- A host table, printed after the day table and only without `--tests`: per host (`unknown` for lines without one), the `cpu_model`, `mem_mb` and `cpus` of its newest gate line (`-` without one), the first and last start, the number of agent runs and of gates. `--csv` writes `metrics-hosts.csv` with the columns `host, cpu_model, mem_mb, cpus, first, last, runs, gates`.
- The scope table gets the host column (Decision 4).
- Every printed value goes through the existing table formatting; `cpu_model` is cleaned when written (Decision 2) and again through `one_line` when printed.

Rejected:
- **Splitting the change, ticket, role, tool and day tables by host.** They are sums; the filter splits them when wanted (ADR-0049 Decision 5 kept them unsplit too).
- **`--until` and `--journal` now.** Out of scope (proposal).

### Decision 6: `[host] name` in the machine settings, shown by status and doctor (REQ-337)

- `schedule.load` accepts an optional top-level table `[host]` with the one key `name`: a string of 1–64 characters from letters, digits, `.`, `_` and `-`, not `unknown`. Another key, another type or value raises `ScheduleError` naming the file and `host` or `host.name`, like the other keys of ADR-0045. A file with only `[host]` loads with no window and no profile, so everything behaves as without a schedule.
- `describe` adds a line `host <id> (<named|from machine id|from hostname>)`, or `host unknown`, used by `orch status` and the doctor check `machine-settings`. Without a settings file, `orch status` and the check still show the host line.
- A reload of a changed file at a loop pass takes the new name for lines written from then on, as a profile switch does; `host_info()` caches the readings, not the name.
- `orch-agent` still never imports `schedule` and never reads the file.

Rejected:
- **A top-level key `host = "…"`.** A table leaves room for more host settings without mixing them with the schedule's top-level tables.
- **Allowing any string.** The id goes into CSV, terminal output and the `--host` option; a narrow pattern keeps it plain.

### Decision 7: Compatibility and record

The journal fields are additive; an older orch ignores them (`journal.read` keeps unknown keys, every reader takes known fields). The `state.json` budget `profile` gains a key; a record without it reads as before. An older orch ignores the `[host]` table, since `schedule.load` reads only `[schedule]` and `[profiles]`. Output changes: the profile text of new lines, the scope table and `metrics-scope.csv`, the new host table, and the status/doctor host line. One `added` fragment. ADR-0064 records Decisions 1–7 and amends ADR-0049 Decisions 1–6 (the profile includes the host and the effective workers), ADR-0045 (the `[host]` table) and ADR-0022 (the new fields).

Rejected:
- **A journal schema version.** Same reason as ADR-0049 Decision 7.

### Invariants

- **No push, tag, merge or branch move.** The change writes journal lines and reads files; it moves no ref.
- **Hooks never stop the loop.** No hook event is added or changed.
- **Journal writes never fail a gate or run (ADR-0022).** Every host reading falls back to the next source or null and never raises.
- **No `shell=True`, no subprocess.** The host readings use `/proc`, `os` and `socket` only.
- **Untrusted data.** Nothing from agent output, ticket text or a test report reaches the host fields; the machine settings are operator configuration (ADR-0045).

## Risks / Trade-offs

- **Like-gate history restarts.** After the upgrade, every new gate line has a host and no older line matches it: `like_gates` is 0, `added_s` and `noise_s` are unknown, and the debt window needs `gate_target_window` new gates before it can file. This is the intended split; the first comparisons return after a few gates (three for `noise_s`).
- **An unnamed container host splits at each rebuild.** Without `[host] name`, the hostname hash changes with the container id. The split is safe (no false comparison) but loses history; the docs tell devcontainer users to name the host, and the Workflow follow-up does it for this workspace.
- **Two machines given the same name** are compared as one. The name is the operator's statement; `orch metrics` shows the CPU model and memory per host so a mismatch is visible.
- **An agent that can write `machine.toml`** could rename the host and so restart or merge comparisons. It changes reports and estimates only, never a merge or an approval; same band as ADR-0045's settings risk (L2/I2, Accepted).
- **Effective workers equal across `auto` and a set value.** If a gate command treats `auto` differently from the CPU count, two different runs are called alike. Accepted; the alternative needs tool knowledge orch does not have.

## Migration

- Nothing to change in `orch.toml`. Existing journals stay readable; their lines read as `host` unknown.
- Optional: set `[host] name` in `machine.toml` on a machine whose hostname is not stable (containers).
- An archived journal from another machine (like the 3175-line one of `beads-orch-gjwa`) has no `host` and still must not be merged into a live journal that holds lines without `host`.
