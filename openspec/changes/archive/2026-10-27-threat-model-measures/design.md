# Design

## Context

- **Approval rules (ADR-0024 Decision 2).** `approval.policy(db)` builds a frozen `Policy` from `orch.toml` alone: `threshold`, `labels`, `paths`, `max_diff_lines`, the `contract_dirs` (ADR, security and schemas directories) and the `config_files` (`orch.toml`, plus the loaded `orch.toml`'s repo-relative path when it lies inside the repo). `approval.decide(inputs, cfg)` is pure. Its rule strings come only from configuration values, never from a diff path, and a `contract_dirs` or `config_files` match adds the `contract-files` points. `approval.fingerprint(tip, cfg)` hashes `asdict(cfg)`, so a changed `Policy` decides a stored unit again.
- **Loaded files.** `hooks.load_plugins` imports each `[plugins] files` entry from `(C.home / f).resolve()` once per process, and each `[plugins] modules` entry by import name. `Config.prompt(name)` reads `C.prompts_dir / name` (`C.home / [workspace] prompts_dir`) when it exists, else the bundled prompt. `C.home` is the directory of `orch.toml`.
- **Approval (ADR-0030 Decision 2).** `cli.cmd_approve` stores `{"by", "at", "tip"}` with `tip = gitops.approval_tip(...)`, a full object id, and prints `<id>: approved; orch run merges it at its next pass.` or `<id>: already approved by <by> at <at>; orch run merges it at its next pass.`. `cli._approved_text` gives the line `approved by <by> at <at>, merges at the next pass of orch run` for `orch status` and `orch pending`. `orch pending` prints one row per `ready-to-merge` ticket, then the approval line, the decision line and the summary. ADR-0030 fixes these lines.
- **Pipeline waits (ADR-0026).** `pipeline._human` creates one `human-task` ticket per `human:<name>` step and returns `done` once `bd show` gives `status == "closed"`. `pipeline._check_hold` resumes a held run once its hold ticket (`needs-human`, `human-task`) is closed or gone. `orch pipeline resume` writes a request into `pipeline_requests`; `_apply_one` closes the hold ticket and resumes. `orch pipeline` commands are refused inside an agent run (REQ-159).
- **Lifecycle guard (REQ-20).** `agents.run_agent` snapshots the run's own ticket and `restore_ticket` undoes changes after the run. Other tickets are not guarded, by design (STRIDE 35: a spec-delta planner closes superseded tickets).
- **Parallel dispatch (ADR-0046).** Agent runs start in worker threads, and the pipeline runs as a `pipeline` job beside them. Several agent runs and a pipeline step can overlap.
- **`closed_at`.** Beads sets `closed_at` on `bd close`, and both test fakes write it (`FAKE_BD_NOW` or the current UTC time, to the second).

## Goals / Non-Goals

**Goals:**
- Under `"policy"`, a change to a configured plugin file or to `prompts_dir` always waits for a human.
- The human can see which commit `orch approve` binds, before and after the command.
- A pipeline human task or hold ticket closed during an agent run does not let the pipeline go on without a human command.

**Non-Goals:**
- Built-in rules for every file the gate or the agents read.
- Telling a human's close from an agent's close by who ran `bd`.
- Changing the lifecycle guard of the run's own ticket.

## Decisions

### 1. A built-in `loaded-file` rule for `[plugins] files` and `prompts_dir`

`Policy` gets one more field, `loaded: tuple[tuple[str, str], ...]`: pairs `("file", <path>)` for each `[plugins] files` entry and `("dir", <path>)` for `prompts_dir`. The paths are repo-relative POSIX paths, resolved from `C.home` like `hooks.load_plugins` does. An entry outside the repo is left out, like the `config_files` rule. `decide` adds the rule `loaded-file:<path>` for each entry that a diff path equals (`file`) or lies below (`dir`, through `_in_dir`). Each match also adds the `contract-files` points. `RULES` gets `loaded-file` after `orch-toml`. The rule string is built from configuration only.

The rule applies only under `"policy"`; `true` already waits and `false` never does. Because `fingerprint` hashes the whole `Policy`, a repo with plugin files or `prompts_dir` decides its stored units once more after the upgrade. That is the documented behaviour of a policy change.

Rejected:
- Documentation only (today's control for R-88). It needs every operator to copy the patterns.
- A built-in rule for `AGENTS.md`, role notes, `tests/fakes/**`, CI files and gate scripts. Their names differ per workspace; orch does not know which files the gate runs. They stay with the recommended `paths` patterns.
- `[plugins] modules`. An import name has no path in the repo; the operator lists the package directory in `paths`.
- A new `orch.toml` key to switch the rule off. The rule only adds waits, and the candidate asks for it "whatever `paths` says".

### 2. The tip is shown as 12 hex characters

The output uses `tip[:12]`, the first 12 characters of the full object id that orch read with `git rev-parse` (`state.OID_RE`). Agents do not write this value. The lines become:

- `orch approve`: `<id>: approved at <tip12>; orch run merges it at its next pass.`, and `<id>: already approved by <by> at <at> (tip <tip12>); orch run merges it at its next pass.`;
- `_approved_text` (`orch status`, `orch pending`): `approved by <by> at <at> (tip <tip12>), merges at the next pass of orch run`;
- `orch pending`, for every `ready-to-merge` row, right below the row: `   tip <tip12>`, from `gitops.approval_tip(...)` read now. When the tip cannot be read, the line is `   tip unreadable`. For an approved row whose branch moved, the two tips differ, and the loop drops the approval at its next pass as today.

`orch pending` stays read-only: `approval_tip` creates no `tickets` entry and calls no `tstate`. This amends ADR-0030 Decisions 2 and 6. Exit codes and every other line stay unchanged.

Rejected:
- The full object id. It is hard to compare by eye, and `git log --oneline` shows 7–12 characters.
- `orch approve <id>@<tip>`, which binds only when the tip matches. It is a new CLI form and needs a decision on prefix lengths; the displayed tip gives the human the same check.

### 3. A close during an agent run waits for `orch pipeline resume`

**Record of agent runs.** `agents.py` keeps a list of `(start, end)` intervals of the agent runs of this process, guarded by a lock. `end` is `None` while the run is running. `run_agent` adds the entry before `_run_once` and sets `end` in a `finally`, so an interrupt or an error ends it too. Entries are pruned when they ended more than 8 days ago. The process start time is kept as well. `agents.ran_during(t: datetime | None) -> bool` returns True when:
- `t` is `None`;
- `t` is before the process start;
- or `t` lies within one second of an interval or after the start of a running one.

It reads the list under the lock and never raises.

**The check.** In `_human`, when the waited-on ticket is closed, and in `_check_hold`, when the hold ticket is closed, the pipeline reads `closed_at` from the same `bd show` row. It parses it as ISO 8601 UTC; a missing or unparsable value counts as `None`. When the entry's `close_check` already names this ticket with state `confirmed`, the pipeline advances or resumes as today and clears `close_check`. Otherwise, when `ran_during(closed_at)` is True, the pipeline:
- does not advance or resume;
- sets `close_check = {"ticket": <id>, "state": "unconfirmed"}`;
- logs `pipeline <repo>: <id> was closed while an agent run was running; run orch pipeline resume <repo> to accept it` once;
- sends one notification with the same text when it sets the field;
- sets the waiting message to the same text, so `orch pipeline` shows it.

A ticket found open again clears `close_check`. A ticket that is gone (`_check_hold` today) counts as closed with `closed_at = None`.

**Confirmation.** The `resume` request in `_apply_one` sets an `unconfirmed` `close_check` to `confirmed`. For a held run, `resume` already resumes the run and closes the hold ticket, so it clears `close_check` as well. `orch pipeline skip <step>` clears it as part of the advance. Every `orch pipeline` command is refused inside an agent run (REQ-159), so only a human outside an agent run confirms.

**State.** `close_check` is a new key of the pipeline entry (`_defaults`, `_entry`). `_entry` reads anything other than `null` or a dict with an id string `ticket` and `state` in `("unconfirmed", "confirmed")` as `null`. A missing key reads as `null`, so older state files load unchanged.

With serial dispatch, a human closing a task between two agent runs sees no change. With parallel dispatch, agent runs overlap most of the time, so a human's close usually needs `orch pipeline resume` too. The log line, the notification and `orch pipeline` say so.

Rejected:
- **Snapshot and reopen (the REQ-20 way, as the candidate first suggested).** orch cannot tell a human's close from an agent's close by status alone. Under parallel dispatch it would reopen most human closes, and the pipeline job could see the close before the run ends.
- **Telling closes apart by Beads actor (`BD_ACTOR`).** The agent controls its own environment and `bd` flags.
- **The run journal as the record of agent runs.** It can be off (`journal.enabled()`), and it is written only when a run ends.
- **Always requiring `orch pipeline resume` after a human task.** It would change every pipeline even when no agent ran.
- **Holding with a new hold ticket.** An agent could close that one too.

### 4. Requirement numbers and the threat model

The ADR assigns the requirement numbers: the next free numbers after the highest one in `docs/` (REQ-274 at the time of writing), in spec order. They are four `spec` requirements, the new requirements of the delta specs of `merge-approval` (two) and `change-pipeline` (two). No `security` REQ is derived, because no new trust-boundary crossing or class of untrusted input is added (ADR-0044 Decision 5): `closed_at` is a Beads field like `status`, read as data and only compared.

The register rows R-88, R-118 and R-143 and STRIDE rows AP8, CP27 and SC10 get the new control and are re-rated under ADR-0044 Decision 2. A row still outside the band keeps `Accepted (human, beads-orch-mz64.15)`.

## Invariants

- **No push, branch moves only through `merge_into`.** Untouched. Decision 1 only makes more merges wait. Decision 2 changes output only. Decision 3 only makes the pipeline wait longer before its next step.
- **Hooks never stop the loop.** No hook event is added or changed.
- **Agent output is untrusted.** `closed_at` comes from Beads and an agent can influence it only by closing the ticket at another time; every unreadable value leads to the stricter path. The rule strings and the tip come from configuration and git.
- **Short commands.** `orch approve` and `orch pending` still only read or record; `orch pending` writes nothing (the short-commands guard is unchanged).

## Risks / Trade-offs

- **[A human must confirm most closes under parallel dispatch]** → the log, the notification and `orch pipeline` name the command. This is the cost of the check, and the user accepts it by approving this proposal.
- **[An agent changes `closed_at` directly in the Dolt database]** → it needs to bypass `bd`. This stays in R-118's residual likelihood and is re-rated in the register.
- **[The clock of Beads and orch differ]** → both run on the same host; the one-second margin covers the seconds resolution of `closed_at`.
- **[Plugin files outside the system repo]** → no rule, as with `config_files`; the docs say so.
- **[Changed output lines]** → scripts that match the old `orch approve` lines break; the `changed` fragment names the new lines.

## Migration Plan

- No configuration change. Existing `state.json` loads unchanged; `close_check` starts as `null`.
- Stored policy decisions of repos with plugin files or `prompts_dir` in the repo are decided once more at the next pass.
- Rollback: an older orch ignores `close_check` (it rebuilds the entry from known keys) and the extra `Policy` field.
