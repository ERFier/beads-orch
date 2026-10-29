# Proposal

## Why

- **A workspace moved machines, and the journal cannot tell.** On 2026-10-28 the beads-orch workspace moved from a Core i5-1235U notebook (2 P + 8 E cores, 12 threads, WSL2, 6 GB for the podman machine) to 6 vCPUs of a Xeon Gold 6542Y in a VM with 24 GB (`beads-orch-gjwa`). Gate lines record `gate_workers` and `nice` (ADR-0049), but not the machine and not what `auto` meant. The `off` profile sets no `gate_workers`, so the gates of both machines read `workers auto, nice 0`: 12 workers before, 6 after.
- **The old journal had to be kept apart by hand.** The old `runs.jsonl` (3175 lines) could not be merged into the live journal, because merging would mix machines. It is read with `orch --config <copy with data_dir> metrics`. Its baseline (full gate median 8m10, integration 1m44, both `auto`) is not comparable with the new machine's gates.
- **Every like-gate comparison mixes machines after a move.** `journal.gate_profile` keys on `(gate_workers, nice)` only. So:
  - `orch metrics` puts gates of different hardware into one profile row and one median;
  - the test budget's wall reference `added_s` and its `noise_s` (ADR-0049 Decision 3) and the gate-debt window (Decision 4) compare a 12-thread notebook gate with a 6-vCPU VM gate and can report a regression or a gain that is only hardware;
  - the gate admission estimate (Decision 6) takes CPU and memory needs of the other machine.
- **`orch metrics` cannot split by machine.** It has only `--since`.
- **Cores alone do not identify a machine.** The two hosts differ in CPU model, core types, memory and virtualisation, not only in the count (user correction of 2026-10-28 on `beads-orch-6qut`). Two gates are alike only on the same host; the effective worker count and `nice` still split within one host.
- **The obvious machine ids are not stable in this devcontainer.** Measured on 2026-10-29 in the current container: `/etc/machine-id` and `/var/lib/dbus/machine-id` do not exist, and the hostname is the container id (`96897809c8ff`), which a container rebuild changes. `docs/development.md` keeps `machine.toml` in the volume `beads-orch-config`, which survives a rebuild and starts empty on a new machine.
- **No saving is claimed.** The change adds journal fields, a stricter like-gate key and a metrics filter; it claims no time, process or test-count saving.

This change takes the candidate `beads-orch-6qut`.

Candidates: beads-orch-6qut

## What Changes

- **Host fields in the journal.** Every agent line and gate line records `host`, a short host id. Every gate line, the reused line included, also records `cpus` (the CPUs orch may use when the gate starts), `cpu_model` and `mem_mb` (total memory), or null where orch cannot read them.
- **A host id that does not leak and can survive a rebuild.** `host` is the `[host] name` of the machine settings file when set; otherwise the first 12 hex digits of a SHA-256 over a fixed prefix and the machine id (`/etc/machine-id`, else `/var/lib/dbus/machine-id`); otherwise the same hash over the hostname; otherwise null. The raw machine id and hostname are never written.
- **Like gates share the host.** The gate profile becomes host, effective workers (`gate_workers`, else `cpus`) and `nice`. Every reader that compares like gates uses it: the debt window, the test budget's `added_s`, `noise_s` and `like_gates`, the scope/profile rows of `orch metrics`, and the gate admission estimate. A line of an older orch without `host` matches only other lines without `host`. The profile text gains `, host <h>`; lines without host keep today's text.
- **`orch metrics` splits by host.** `--host <h>` limits every table to one host (`--host unknown`: lines without a host). A new host table lists each host with its CPU model, memory, `cpus`, first and last start, runs and gates; `--csv` writes `metrics-hosts.csv`. The scope table and `metrics-scope.csv` show each row's host.
- **The machine settings can name the host.** `machine.toml` gets an optional table `[host]` with the key `name`. `orch status` and the doctor check `machine-settings` show the host id and its source (named, machine id, hostname).
- **Docs:** ADR-0064 and its line in `docs/decisions.md`; a threat-model assessment; `docs/run-statistics.md`, `docs/architecture.md`, `docs/development.md`; one `added` fragment.

New: the journal fields `host` (agent and gate lines), `cpus`, `cpu_model` and `mem_mb` (gate lines); the `machine.toml` key `[host] name`; the option `orch metrics --host`; the CSV file `metrics-hosts.csv` and the column `host` of `metrics-scope.csv`; the key `host` in the `state.json` `test_budget` record's `profile`. No new `orch.toml` key, result-file field, hook event, kind, label, CLI command, module of `beads_orch` or dependency. Not BREAKING: the fields are additive, older lines read with a stated default, and an older orch ignores both the new fields and the `[host]` table.

Out of scope:
- `orch metrics --until <date>` and `orch metrics --journal <file>` (reading an archived journal without a config copy), both named as options in the candidate. `--host` gives the machine split the candidate asks for; a period split and a journal path option are left to a later candidate.
- Back-filling `host` into older lines or into the archived journal. Nothing in a line says which machine wrote it.
- Agent-run estimates and agent comparisons by host (ADR-0049 non-goal); agent lines record `host` for the `--host` filter only.
- Remote gate backends (`beads-orch-nqhi`): they will record the host that ran the gate with the same fields.
- Normalising times across hosts.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `run-journal`: journal lines record the host (REQ-334), and like gates share host, effective workers and nice (REQ-335).
- `run-metrics`: `orch metrics --host` and the host table (REQ-336).
- `office-hours`: the machine settings can name the host, and `orch status` and `orch doctor` show the host id (REQ-337).

## Impact

- **Code:**
  - `schedule.py`: the `[host]` table in `load`, the host description in `describe`, and `host_info()` (host id, its source, `cpu_model`, `mem_mb`, cached per process) and `usable_cpus()`.
  - `journal.py`: `append_agent` and `append_gate` take the host fields; `gate_profile` returns `(host, workers, nice)`; `profile_text`, `debt_window`, `test_budget`, `budget_suffix` and `scope_rows` follow; a `host_rows` table and a host filter.
  - `gitops.py`: `_gate_once` records `cpus` next to the profile; `_journal_gate` and the release gate pass the host fields; `pool_need` passes the active profile with this host.
  - `agents.py`: the agent line gets `host`.
  - `pool.py`: `estimate` compares with the new profile.
  - `cli.py`: `orch metrics --host`, the host table, `metrics-hosts.csv`, the scope table's host column; `orch status` shows the host.
  - `doctor.py`: `machine-settings` shows the host.
- **Tests:** offline. `tests/unit` for the host id, the fields, the profile, the consumers, the metrics tables and the settings; `tests/integration` for a gate line written by a real gate run and for `orch metrics --host` as a command. No new e2e test. `tests/fakes/` unchanged. No existing test changes its expectations except where it lists every key or column of a gate line, `metrics-scope.csv` or the budget's `profile` record.
- **Docs:** ADR-0064, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/run-statistics.md`, `docs/architecture.md`, `docs/development.md`, `changelog.d/+host-in-journal.added.md`.
- **Invariants:** no push, tag, merge or branch move; hooks untouched; a failed host reading gives null and never fails a gate or a run; `orch-agent` still never reads the machine settings.
