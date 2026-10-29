## ADDED Requirements

### Requirement: Journal lines record the host
Each agent and gate line SHALL carry `host`: the machine settings' `[host] name` when set, else the first 12 hex digits of a SHA-256 over a fixed prefix and the machine id, else over the hostname, else null; never the raw machine id or hostname. Each gate line, reused ones included, SHALL also carry `cpus` (the CPUs orch may use at gate start), `cpu_model` and `mem_mb`, null where unreadable. Readers SHALL treat a line without them as null.

#### Scenario: Named host
- **WHEN** the machine settings set `[host] name = "xeon-vm"` and a merge gate runs where orch may use 6 CPUs
- **THEN** its gate line has `host` `xeon-vm`, `cpus` 6, the CPU model and the total memory in MB

#### Scenario: Host from the machine id
- **WHEN** no host name is set and `/etc/machine-id` holds a machine id
- **THEN** every new agent and gate line has a `host` of 12 hex digits, and the machine id appears nowhere in `runs.jsonl`

#### Scenario: Container without a machine id
- **WHEN** no host name is set, no machine id file exists and the hostname is `96897809c8ff`
- **THEN** the lines have a `host` of 12 hex digits derived from the hostname, and `96897809c8ff` appears nowhere in `runs.jsonl`

#### Scenario: Reused gate
- **WHEN** a gate is reused on host `xeon-vm` with 6 usable CPUs
- **THEN** its gate line with outcome `reused` has `host` `xeon-vm` and `cpus` 6, and no resource fields

#### Scenario: Unreadable readings
- **WHEN** `/proc/cpuinfo` and `/proc/meminfo` cannot be read
- **THEN** the gate line has `cpu_model` and `mem_mb` null, and the gate result and its journal line are written as usual

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds agent and gate lines without `host`, `cpus`, `cpu_model` and `mem_mb`
- **THEN** `orch logs` and `orch metrics` read them, and their host is shown as `unknown`

### Requirement: Like gates share host, effective workers and nice
A gate's profile SHALL be its `host`, its effective workers (`gate_workers`, else `cpus`, else auto) and `nice`. Every comparison of like gates (debt window, budget wall reference and noise, metrics profile rows, gate admission estimates) SHALL use it. A line without `host` SHALL match only lines without `host`; a malformed `host` or `cpus` SHALL match no profile. A profile with a host SHALL be shown with `, host <h>` appended.

#### Scenario: Move to another machine
- **WHEN** the earlier full merge gates ran on host `a` with `cpus` 12 and G runs on host `b` with `cpus` 6, all without `gate_workers` and with `nice` 0
- **THEN** G's `like_gates` is 0, `added_s` and `noise_s` are unknown, and the budget log line names `workers 6, nice 0, host b`

#### Scenario: Set and automatic workers on one host
- **WHEN** on host `b` with `cpus` 6 one gate ran with `gate_workers` 6 and another without `gate_workers`, both with `nice` 0
- **THEN** both have the profile `workers 6, nice 0, host b`

#### Scenario: Resized machine
- **WHEN** on host `b` an automatic gate ran with `cpus` 6 and a later one with `cpus` 8
- **THEN** they have different profiles

#### Scenario: First gates after the upgrade
- **WHEN** a repo with `gate_target_window = 10` has ten passed full merge gates without `host` and then one on host `b`
- **THEN** the debt window holds only the gate on host `b`, no gate-debt ticket is filed, and the test budget of that gate's change has `like_gates` 0

#### Scenario: Older lines keep their profile
- **WHEN** a journal holds only gate lines without `host` and `cpus`
- **THEN** the debt window, the test budget and `orch metrics` give the same results and texts as before this change

#### Scenario: Estimates on this host
- **WHEN** the next merge gate of `app` runs on host `b`, and the last merge gates of `app` with resource fields ran on host `a` and host `b` with the same `gate_workers` and `nice`
- **THEN** its estimates use only the gates of host `b`; without such a gate on host `b`, they use the gates of any profile as before

#### Scenario: Malformed host
- **WHEN** a gate line has `host` 42, `host` `a b` with a control character, or `cpus` `true`
- **THEN** no comparison of like gates uses it, and `orch metrics` shows its profile as `unknown`
