# ADR-0047: Threat-model measures: a `loaded-file` approval rule, the approved tip in the output, and a confirmed close of pipeline waits

Status: Accepted · Date: 2026-10-27 · Candidates `beads-orch-04xt`, `beads-orch-u1nr`, `beads-orch-328c` · Spec `openspec/changes/threat-model-measures` · Amends ADR-0024 Decision 2 (the rule list) and ADR-0030 Decisions 2 and 6 (the output lines of `orch approve`, `orch pending` and `orch status`) · Builds on ADR-0026 (pipeline `human:` steps and holds), ADR-0046 (parallel dispatch: agent runs overlap the pipeline job), ADR-0044 (risk rating and acceptance band; Decision 5 no new `security` REQ without a new trust-boundary crossing), REQ-20 (lifecycle guard of the run's own ticket), REQ-159 (`orch pipeline` refused inside agent runs)

## Context

- **Three accepted risks have cheap measures.** The threat-model-scope re-rating (`beads-orch-mz64.15`, 2026-10-26, under ADR-0044) left R-88 (L1/I3), R-118 (L2/I3) and R-143 (L1/I3) outside the band (L ≤ 2 and I ≤ 2). The user accepted them on 2026-10-26. The register names one optional measure for each, filed as candidates `beads-orch-04xt`, `beads-orch-u1nr` and `beads-orch-328c`; this change takes all three.
- **R-88: files orch loads merge without a human unless the operator lists them.** Under `require_approval = "policy"`, the rules name the ADR, security and schemas directories and `orch.toml` (ADR-0024 Decision 2). They do not name the `[plugins] files` that `hooks.load_plugins` imports at startup, or the `prompts_dir` that `Config.prompt` reads for every agent run. Such a change merges without a human when its score stays below the threshold and `paths` does not name the file. Today only the recommended `paths` patterns in `docs/extending.md` (REQ-131 (d)) cover them.
- **R-118: an agent can close a pipeline human task.** The `human:<name>` step waits until its ticket is closed (`pipeline._human`), and a held run resumes when its hold ticket is closed (`pipeline._check_hold`). Any agent with `bd` can close either ticket. The lifecycle guard (REQ-20) covers only the run's own ticket. A release or deploy can then go ahead without the human check it was configured to wait for. Beads history shows the close afterwards, but nothing stops it.
- **R-143: the human cannot see which commit `orch approve` binds.** `orch approve` stores the branch tip it reads at that moment (ADR-0030 Decision 2). Its output lines and `orch pending` do not show the tip, so a commit that lands between the human's review and the command goes unnoticed. ADR-0030 fixes these output lines, so showing the tip needs an amendment.
- **Not measured:** how often each risk would happen. No requirement depends on a frequency. The change claims no saving.

Code facts the decisions rely on:

- **Approval rules (ADR-0024 Decision 2).** `approval.policy(db)` builds a frozen `Policy` from `orch.toml` alone: `threshold`, `labels`, `paths`, `max_diff_lines`, the `contract_dirs` (ADR, security and schemas directories) and the `config_files` (`orch.toml`, plus the loaded `orch.toml`'s repo-relative path when it lies inside the repo). `approval.decide(inputs, cfg)` is pure. Its rule strings come only from configuration values, never from a diff path, and a `contract_dirs` or `config_files` match adds the `contract-files` points. `approval.fingerprint(tip, cfg)` hashes `asdict(cfg)`, so a changed `Policy` decides a stored unit again.
- **Loaded files.** `hooks.load_plugins` imports each `[plugins] files` entry from `(C.home / f).resolve()` once per process, and each `[plugins] modules` entry by import name. `Config.prompt(name)` reads `C.prompts_dir / name` (`C.home / [workspace] prompts_dir`) when it exists, else the bundled prompt. `C.home` is the directory of `orch.toml`.
- **Approval (ADR-0030 Decision 2).** `cli.cmd_approve` stores `{"by", "at", "tip"}` with `tip = gitops.approval_tip(...)`, a full object id, and prints `<id>: approved; orch run merges it at its next pass.` or `<id>: already approved by <by> at <at>; orch run merges it at its next pass.`. `cli._approved_text` gives the line `approved by <by> at <at>, merges at the next pass of orch run` for `orch status` and `orch pending`. `orch pending` prints one row per `ready-to-merge` ticket, then the approval line, the decision line and the summary.
- **Pipeline waits (ADR-0026).** `pipeline._human` creates one `human-task` ticket per `human:<name>` step and returns `done` once `bd show` gives `status == "closed"`. `pipeline._check_hold` resumes a held run once its hold ticket (`needs-human`, `human-task`) is closed or gone. `orch pipeline resume` writes a request into `pipeline_requests`; `_apply_one` closes the hold ticket and resumes. `orch pipeline` commands are refused inside an agent run (REQ-159).
- **Lifecycle guard (REQ-20).** `agents.run_agent` snapshots the run's own ticket and `restore_ticket` undoes changes after the run. Other tickets are not guarded, by design (STRIDE 35: a spec-delta planner closes superseded tickets).
- **Parallel dispatch (ADR-0046).** Agent runs start in worker threads, and the pipeline runs as a `pipeline` job beside them. Several agent runs and a pipeline step can overlap.
- **`closed_at`.** Beads sets `closed_at` on `bd close`, and both test fakes write it (`FAKE_BD_NOW` or the current UTC time, to the second).

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The four added requirements get ids in spec order and class `spec` in the threat model's Requirement index (no REQ rows); tests are named `test_req275_…` … `test_req278_…`. REQ-275..REQ-278 were the next free ids after REQ-274 on `develop` (3515706, 2026-10-27).

| ID | Requirement | Capability |
|---|---|---|
| REQ-275 | Files orch loads always need a human | `merge-approval` |
| REQ-276 | The approved tip is shown | `merge-approval` |
| REQ-277 | A close during an agent run waits for a human | `change-pipeline` |
| REQ-278 | orch pipeline resume confirms a close | `change-pipeline` |

## Decision

### 1. A built-in `loaded-file` rule for `[plugins] files` and `prompts_dir` (REQ-275; candidate `beads-orch-04xt`)

`Policy` gets one more field, `loaded: tuple[tuple[str, str], ...]`: pairs `("file", <path>)` for each `[plugins] files` entry and `("dir", <path>)` for `prompts_dir`. The paths are repo-relative POSIX paths, resolved from `C.home` like `hooks.load_plugins` does. An entry outside the repo is left out, like the `config_files` rule. `decide` adds the rule `loaded-file:<path>` for each entry that a diff path equals (`file`) or lies below (`dir`, through `_in_dir`). Each match also adds the `contract-files` points. `RULES` gets `loaded-file` after `orch-toml`. The rule string is built from configuration only, never from a diff path.

The rule applies only under `"policy"`; `require_approval = true` already waits and `false` never does. Because `fingerprint` hashes the whole `Policy`, a repo with plugin files or `prompts_dir` inside it decides its stored units once more after the upgrade. That is the documented behaviour of a policy change.

Rejected:

- **Documentation only** (today's control for R-88). It needs every operator to copy the patterns.
- **A built-in rule for `AGENTS.md`/`CLAUDE.md`, role notes, `.gitattributes`, `tests/fakes/**`, CI files and gate scripts.** Their names differ per workspace; orch does not know which files the gate runs. They stay with the recommended `paths` patterns, and R-88 keeps its rating for them.
- **`[plugins] modules`.** An import name resolves through `sys.path` and has no path in the repo; the operator lists the package directory in `paths`.
- **A new `orch.toml` key to switch the rule off.** The rule only adds waits, and the candidate asks for it "whatever `paths` says".

### 2. The tip is shown as 12 hex characters (REQ-276; candidate `beads-orch-328c`)

The output uses `tip[:12]`, the first 12 characters of the full object id that orch read with `git rev-parse` (`state.OID_RE`). Agents do not write this value. The lines become, verbatim:

- `orch approve`, new approval: `<id>: approved at <tip12>; orch run merges it at its next pass.`
- `orch approve`, existing approval: `<id>: already approved by <by> at <at> (tip <tip12>); orch run merges it at its next pass.`
- `cli._approved_text` (`orch status`, `orch pending`): `approved by <by> at <at> (tip <tip12>), merges at the next pass of orch run`
- `orch pending`, for every `ready-to-merge` row, right below the row: `   tip <tip12>` (three spaces), from `gitops.approval_tip(...)` read now; when the tip cannot be read, `   tip unreadable`. For an approved row whose branch moved, the stored and the current tip differ, and the loop drops the approval at its next pass as today.

`orch pending` stays read-only: `approval_tip` creates no `tickets` entry and calls no `tstate`; the short-commands guard is unchanged. This amends ADR-0030 Decisions 2 and 6. Exit codes and every other line stay unchanged.

Rejected:

- **The full object id.** It is hard to compare by eye, and `git log --oneline` shows 7–12 characters.
- **`orch approve <id>@<tip>`, which binds only when the tip matches.** It is a new CLI form and needs a decision on prefix lengths; the displayed tip gives the human the same check.

### 3. A close during an agent run waits for `orch pipeline resume` (REQ-277, REQ-278; candidate `beads-orch-u1nr`)

**Record of agent runs.** `agents.py` keeps a list of `(start, end)` intervals of the agent runs of this process, guarded by a lock. `end` is `None` while the run is running. `run_agent` adds the entry before `_run_once` and sets `end` in a `finally`, so an interrupt or an error ends it too. Entries are pruned when they ended more than 8 days ago. The process start time is kept as well. `agents.ran_during(t: datetime | None) -> bool` returns True when:

- `t` is `None`;
- `t` is before the process start;
- or `t` lies within one second of an interval, or after the start of a running one.

Otherwise it returns False. It reads the list under the lock and never raises.

**The check.** In `_human`, when the waited-on ticket is closed, and in `_check_hold`, when the hold ticket is closed, the pipeline reads `closed_at` from the same `bd show` row. It parses it as ISO 8601 UTC; a missing or unparsable value counts as `None`. When the entry's `close_check` already names this ticket with state `confirmed`, the pipeline advances or resumes as today and clears `close_check`. Otherwise, when `ran_during(closed_at)` is True, the pipeline:

- does not advance or resume;
- sets `close_check = {"ticket": <id>, "state": "unconfirmed"}`;
- logs `pipeline <repo>: <id> was closed while an agent run was running; run orch pipeline resume <repo> to accept it` once;
- sends one notification with the same text when it sets the field;
- sets the waiting message to the same text, so `orch pipeline` shows it.

A ticket found open again clears `close_check`. A ticket that is gone (`_check_hold` today) counts as closed with `closed_at = None`. A close outside every agent run, after this `orch run` started, works as today.

**Confirmation.** The `resume` request in `_apply_one` sets an `unconfirmed` `close_check` to `confirmed`. For a held run, `resume` already resumes the run and closes the hold ticket, so it clears `close_check` as well. `orch pipeline skip <step>` clears it as part of the advance. Every `orch pipeline` command is refused inside an agent run (REQ-159), so only a human outside an agent run confirms.

**State.** `close_check` is a new key of the repo's pipeline entry in `state.json` (`_defaults`, `_entry`): `null` or `{"ticket": <id>, "state": "unconfirmed" | "confirmed"}`. `_entry` reads anything other than `null` or a dict with an id string `ticket` and `state` in `("unconfirmed", "confirmed")` as `null`. A missing key reads as `null`, so older state files load unchanged.

With serial dispatch, a human closing a task between two agent runs sees no change. With parallel dispatch, agent runs overlap most of the time, so a human's close usually needs `orch pipeline resume` too. The log line, the notification and `orch pipeline` say so.

Rejected:

- **Snapshot and reopen (the REQ-20 way, as the candidate first suggested).** orch cannot tell a human's close from an agent's close by status alone. Under parallel dispatch it would reopen most human closes, and the pipeline job could see the close before the run ends.
- **Telling closes apart by Beads actor (`BD_ACTOR`).** The agent controls its own environment and `bd` flags.
- **The run journal as the record of agent runs.** It can be off (`journal.enabled()`), and it is written only when a run ends.
- **Always requiring `orch pipeline resume` after a human task.** It would change every pipeline even when no agent ran.
- **Holding with a new hold ticket.** An agent could close that one too.

### 4. Requirement numbers and the threat model

This ADR assigns REQ-275..REQ-278 (see "Requirement numbers"): the next free numbers after the highest one in `docs/` (REQ-274), in spec order. They are four `spec` requirements, the new requirements of the delta specs of `merge-approval` (two) and `change-pipeline` (two), listed in the Requirement index of `docs/security/threat-model.md` with class `spec`. No `security` REQ is derived, because no new trust-boundary crossing or class of untrusted input is added (ADR-0044 Decision 5): `closed_at` is a Beads field like `status`, read as data and only compared.

The register rows R-88, R-118 and R-143 and STRIDE rows AP8, CP27 and SC10 get the new control and are re-rated under ADR-0044 Decision 2 (a later ticket of this change). A row still outside the band keeps `Accepted (human, beads-orch-mz64.15)`.

### Non-goals

- Built-in rules for every file the gate or the agents read (see Decision 1, rejected).
- Telling a human's close from an agent's close by who ran `bd`.
- Changing the lifecycle guard of the run's own ticket (REQ-20).
- Reopening a closed pipeline ticket, and guarding pipeline tickets other than the waited-on human task and hold ticket (proposal, plan and ranking tickets are agent-run tickets with their own checks).
- Changing this repo's `require_approval = false`.

## Invariants

- **No push, branch moves only through `merge_into`.** Untouched. Decision 1 only makes more merges wait. Decision 2 changes output only. Decision 3 only makes the pipeline wait longer before its next step. None moves a branch or skips an approval.
- **Hooks never stop the loop.** No hook event is added or changed.
- **Agent output is untrusted.** `closed_at` comes from Beads and an agent can influence it only by closing the ticket at another time; every unreadable value leads to the stricter path. The rule strings and the tip come from configuration and git.
- **Short commands.** `orch approve` and `orch pending` still only read or record; `orch pending` writes nothing (the short-commands guard is unchanged).

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A human must confirm most closes under parallel dispatch.** | The log, the notification and `orch pipeline` name `orch pipeline resume <repo>`. This is the cost of the check; the user accepts it by approving the proposal. |
| **An agent changes `closed_at` directly in the Dolt database.** | It needs to bypass `bd`. This stays in R-118's residual likelihood and is re-rated in the register. |
| **The clocks of Beads and orch differ.** | Both run on the same host; the one-second margin covers the seconds resolution of `closed_at`. |
| **Plugin files outside the system repo.** | No rule, as with `config_files`; the docs say so. |
| **Changed output lines.** | Scripts that match the old `orch approve` lines break; the `changed` fragment names the new lines. |

Other consequences:

- Contract surface: new state key `close_check` in the pipeline entry of each repo in `state.json`; new rule `loaded-file` in `RULES`; new field `Policy.loaded`; changed output lines of `orch approve`, `orch pending` and `orch status` (Decision 2). **No** new `orch.toml` key, result-file field, journal field, hook event, kind, label, prompt placeholder, CLI command or dependency. Not BREAKING for `orch.toml`, `state.json` or result files.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged: both fakes already write `closed_at`. The bundled prompts are unchanged.
- One `added` and one `changed` changelog fragment for the change.

## Implementation guidance

### `src/beads_orch/approval.py`

```python
RULES = (
    "label",
    "path",
    "diff-size",
    "adr-dir",
    "security-dir",
    "schemas-dir",
    "orch-toml",
    "loaded-file",
    "inputs-unavailable",
)


@dataclass(frozen=True)
class Policy:
    ...  # existing fields unchanged
    # ("file", <path>) | ("dir", <path>), repo-relative POSIX
    loaded: tuple[tuple[str, str], ...] = ()
```

- `policy(db)`: for each `C.plugins.get("files", [])` entry `f`, resolve `(C.home / f).resolve()`; keep it as `("file", <relative POSIX path>)` only when it lies inside `repo_path(db).resolve()`. Same for `C.prompts_dir` as `("dir", <path>)` when set. Entries outside the repo are left out silently.
- `decide(inputs, cfg)`: for each `(kind, p)` in `cfg.loaded` and any file path `f` with `f == p` (`file`) or `_in_dir(f, p)` (`dir`), add the rule `loaded-file:<p>` once and the `contract-files` points; under `"policy"` a matched rule makes `human` True. Rules stay in `RULES` order.
- `fingerprint` is unchanged (it already hashes `asdict(cfg)`).

### `src/beads_orch/cli.py`

- `cmd_approve`: print the two lines of Decision 2 with `tip[:12]` (new approval) or the stored `tip[:12]` (existing approval).
- `_approved_text(entry) -> str`: `approved by <by> at <at> (tip <tip12>), merges at the next pass of orch run`.
- `cmd_pending`: below each `ready-to-merge` row print `   tip <tip12>` from `gitops.approval_tip(...)`, or `   tip unreadable` when it returns nothing or raises an orch error; no state write.

### `src/beads_orch/agents.py`

```python
_RUNS_LOCK = threading.Lock()
_RUNS: list[list[datetime | None]] = []  # [start, end]; end None while running
_PROCESS_START: datetime = datetime.now(UTC)
_KEEP = timedelta(days=8)
_MARGIN = timedelta(seconds=1)


# Never raises. True for None, t < _PROCESS_START,
# start - 1 s <= t <= end + 1 s, or t >= start - 1 s of a running run.
def ran_during(t: datetime | None) -> bool: ...


# Test helper: replaces the process start and the recorded intervals.
def _reset_runs(start: datetime, runs: list[tuple[datetime, datetime | None]]) -> None: ...
```

`run_agent` appends `[now, None]` under the lock before `_run_once`, sets `end` in a `finally`, and prunes entries whose `end` is more than `_KEEP` ago.

### `src/beads_orch/pipeline.py`

- `_defaults()` gets `"close_check": None`; `_entry(s, db)` normalizes it as in Decision 3 "State".
- A helper `_closed_at(row: dict) -> datetime | None` parses `closed_at` (ISO 8601, UTC; `Z` accepted), `None` on any error.
- A helper `_close_needs_confirm(db: str, e: dict, tid: str, closed_at: datetime | None) -> bool`: returns False and clears `close_check` when it names `tid` as `confirmed`; else, when `agents.ran_during(closed_at)`, sets `close_check` to `unconfirmed` (logging and notifying only when it was not already set for `tid`), sets the waiting message and returns True; else False.
- `_human`: when the ticket is closed and `_close_needs_confirm(...)` is True, return the waiting outcome; an open ticket clears `close_check`.
- `_check_hold`: same check before resuming; a gone ticket uses `closed_at = None`.
- `_apply_one`: `resume` sets an `unconfirmed` `close_check` to `confirmed`, and for a held run clears it when it resumes; `skip` clears it.

Error paths: an unparsable `closed_at` or a gone ticket → `None` → the stricter path (wait); a malformed `close_check` in `state.json` → `null`; a failed notification is logged and does not stop the pipeline (as today).

### Tests (offline; `tests/fakes/` unchanged)

- REQ-275: unit, `tests/unit/test_approval_decide.py` (`Policy` built directly, "Plugin file changed", "Prompt override changed") and `tests/unit/test_config_approval.py` ("Plugin file outside the repo").
- REQ-276: integration, `tests/integration/test_approve_records.py` ("Approve prints the tip") and `tests/integration/test_approval_show.py` ("Pending shows the tip before approval", "Branch moved after the approval"); existing assertions on the old lines in `tests/integration/test_req_status_text.py` and `tests/integration/test_manual_pause.py` move to the new lines; `tests/unit/test_short_commands.py` passes unchanged.
- REQ-277: unit, `tests/unit/test_agents.py` (`ran_during` cases, `end` set after an exception), `tests/unit/test_step_kinds.py` (fake `bd` with `FAKE_BD_NOW`, `ran_during` monkeypatched; one log line and one notification across two passes) and `tests/unit/test_pipeline_hold.py`.
- REQ-278: unit, `tests/unit/test_step_kinds.py` ("Human confirms", "Ticket reopened") and `tests/unit/test_pipeline_state.py` (`close_check` round-trip, malformed and missing read as `null`); integration, `tests/integration/test_pipeline_cli.py` ("Confirmation from an agent run" is refused).

No e2e test: the loop's order does not change.

### Docs

`docs/extending.md` (the `loaded-file` rule, with the note that `[plugins] modules`, `AGENTS.md`, tests and CI files still need `paths`; the `human:` step and hold sections; the `orch approve` and `orch pending` examples), `docs/architecture.md` (approval rules, the pipeline wait, `agents.ran_during`), `docs/security/threat-model.md` (R-88, R-118, R-143, STRIDE AP8, CP27, SC10), `changelog.d/+threat-model-measures.added.md` and `changelog.d/+threat-model-measures.changed.md`.

## Migration

- No configuration change; no affected workspace needs a migration step.
- Existing `state.json` loads unchanged; `close_check` starts as `null`.
- Stored policy decisions of repos with plugin files or `prompts_dir` inside the repo are decided once more at the next pass (the `fingerprint` of the changed `Policy`).
- Scripts that match the old `orch approve`, `orch pending` or `orch status` approval lines must match the new lines of Decision 2.
- Rollback: an older orch ignores `close_check` (it rebuilds the entry from known keys) and the extra `Policy` field.
