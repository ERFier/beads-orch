# ADR-0014: Single-repo mode from the system repo's level

Status: Accepted · Date: 2026-10-12 · Builds on ADR-0003 (OpenSpec changes), ADR-0011 (`ConfigError` at load and reload, REQ-32) · Amended by ADR-0074 (decision records)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0074](0074-decision-records.md): text of the decision-documentation ticket only; routing unchanged.

## Context

A workspace names one repo as `[workspace] system_repo` (`C.system`). The code uses `C.system` for two different purposes:

- **Level decisions** ("is this the system level?"), eight sites:
  1. `cli.cmd_plan`: `"system-plan" if db == C.system else "plan"`.
  2. `cli.cmd_ask`: the label `role:answer-system` vs `role:answer-opus`, and the answerer collapse `"opus" if a.answerer == "system" and db == C.system`.
  3. `kinds._plan_mitigations`: `"system-plan" if db == C.system else "plan"`.
  4. `kinds._file_new_threats`: a `"system": true` threat goes to `(C.system, "system-security-arch")`.
  5. The answer attribution in `kinds` (`process_answer`): `"system architect" if db == C.system else "architect"`.
  6. The target check in `kinds.process_delegate`: `target not in C.repos or target == C.system`.
  7. `state.add_pending_decision`: `"system-arch" if target == C.system else "arch"`.
  8. `gitops.reference_dirs`: `reference = "system"` adds the system snapshot when `db != C.system`.
- **Identity** ("which repo coordinates?"):
  - the order of `config.all_dbs()` (system DB first);
  - `state._dbs_for` (the system DB's decisions plus the repo's own);
  - the "System decisions" heading in `state.decisions_text`;
  - the question-mirror target in `cli.cmd_ask` (`answerer == "system"`);
  - the `$SYSTEM_*` / `$SYS_*` prompt placeholders (`agents.py`, `speckit.py`);
  - `loop.sync_work_packages` (closing the system's `awaiting-repo` ticket);
  - the default repo of `cmd_plan` (`a.repo or C.system`) and of `spec-constitution`.

`loop.next_ticket` already matches a role to a ticket's DB by `level_of(db)`, and `specs.py` already picks `system-spec-archive` by `level_of(repo)`.

A repo that manages itself has no separate coordination repo. Today it works only if `orch.toml` redefines `system-plan`, `system-arch`, `system-security-arch` and `answer-system` at `level = "repo"`: the level-decision sites pick a system role because the ticket lives in `C.system`, and `next_ticket` dispatches it only because the override has the repo's level. This repo's `orch.toml` and the single-repo template of `orch init` (`src/beads_orch/templates/orch.toml`, block "single-repo overrides", comment `TODO(single-repo-mode)`) carry that workaround.

This ADR records design Decisions 1–3, 6 and 7 of `openspec/changes/single-repo-mode/design.md` (delta specs `ticket-routing`, `workspace-config`, `workspace-init`), with its Risks and Migration Plan. Design Decision 4 (`cmd_ask`) is part of Decision 2 here; design Decision 5 (the test fixture) concerns only tests and needs no ADR. The security requirements of this change are written by the security-architect ticket of the epic.

## Decision

### 1. The mode follows from the system repo's level

The workspace is in **single-repo mode** when the repo named by `[workspace] system_repo` has `level = "repo"` (`level` defaults to `"repo"`). Otherwise it is in **multi-repo mode**. No new `orch.toml` key is added.

Multi-repo configs (system repo `level = "system"`) behave byte-for-byte as before; the existing multi-repo tests pass without edits.

### 2. `is_system_level(db)` at the eight level-decision sites only

New helper in `src/beads_orch/config.py`, next to `level_of`:

```python
# Two questions, two checks: "is this the system level?" (role choice) uses
# is_system_level(db); "which repo coordinates?" (identity: all_dbs order,
# decisions, mirror, $SYSTEM_* placeholders) uses C.system. ADR-0014.
def is_system_level(db: str) -> bool:
    return level_of(db) == "system"
```

It replaces the `C.system` comparison at the eight sites of the Context and nowhere else. Identity uses stay unchanged. Resulting mapping in single-repo mode (multi-repo: unchanged):

| Site | Multi-repo, ticket in the system repo | Single-repo |
|---|---|---|
| `cmd_plan` (no `--repo`) | `role:system-plan` | `role:plan` |
| `_plan_mitigations` | `role:system-plan` | `role:plan` |
| `_file_new_threats`, `"system": true` | `C.system`, `role:system-security-arch` | `db` (same repo), `role:security-arch` |
| `cmd_ask --answerer opus\|system` | `role:answer-system` | `role:answer-opus`, no mirror |
| `add_pending_decision` | `role:system-arch` | `role:arch` |
| answer attribution | "system architect" | "architect" |
| `process_delegate` target check | rejects `C.system` | rejects any target with `is_system_level(target)` |
| `reference_dirs`, `reference = "system"` | system snapshot for `db != C.system` | `[]` |

Two sites need more than a swap:

- **`cmd_ask`:** only the label condition changes, to `is_system_level(db)`. The collapse `answerer = "opus" if a.answerer == "system" and db == C.system else a.answerer` stays as written: in single-repo mode every ticket's `db` is `C.system`, so `--answerer system` collapses to `opus`, and since the answerer is then no longer `system`, no mirror is created.
- **`process_delegate`:** rejects with `target not in C.repos or is_system_level(target)`. In a valid multi-repo config with one system-level repo this is exactly `C.system`.
- **`reference_dirs`:** `if ref == "system" and is_system_level(C.system) and db != C.system: return refresh_snapshot([C.system])`. In single-repo mode it returns `[]` as before, now because there is no system level rather than by the accident of identity, and no `.orch-snapshot/<repo>` is created.

`_file_new_threats` chooses `(C.system, "system-security-arch") if system and is_system_level(C.system) else (db, "security-arch")`. `add_pending_decision` keeps its `target` computation (identity: mirror or system DB) and chooses `"system-arch" if is_system_level(target) else "arch"`.

### 3. A mixed config is rejected at load

In `Config.load`, after `self.system` is set, read the system repo's level from the loaded `[repos]` table (not via `level_of`, which reads the global `C` that is not yet updated during `load`). If it is `"repo"` and `len(self.repos) > 1`, raise `ConfigError` with exactly:

```
orch.toml: system_repo '<x>' has level "repo": that is single-repo mode and allows only one repo. Set level = "system" for '<x>' or remove the other repos.
```

This is the path of the gate keys (REQ-32, ADR-0011): `cli.main` turns `ConfigError` into exit 2 before any `bd` write or dispatch, and `reload_if_changed` logs `config reload failed: ...` and keeps the previous configuration. No new error path is added.

A `system_repo` that names no entry of `[repos]` stays out of scope: the check skips it (no new error), and it fails later with a `KeyError` as today.

### 4. System roles are optional in single-repo mode; legacy overrides stay harmless

In single-repo mode a config needs none of `system-plan`, `system-arch`, `system-security-arch`, `answer-system`, `system-spec-archive` and `delegate`. Existing repo-level overrides of these names are never routed to by the new code. A ticket already labelled `role:system-plan` (or another overridden system role) still dispatches when the config defines that role at `level = "repo"`, because `next_ticket` compares levels only. No special code.

### 5. The single-repo `orch init` template drops its overrides

`src/beads_orch/templates/orch.toml` loses the "single-repo overrides" block (`system-plan`, `system-arch`, `system-security-arch`, `answer-system` at `level = "repo"`) and its `TODO(single-repo-mode)` comment. The generated config loads in single-repo mode and defines none of the six roles of Decision 4 (MODIFIED `workspace-init` requirement "Generated single-repo configuration is complete").

## Rejected alternatives

- **An explicit `[workspace] mode` key.** A second source of truth that can contradict `level`, and every existing single-repo config would need a migration.
- **"Exactly one repo in `[repos]`" as the trigger.** Changes the behaviour of a one-repo workspace whose repo is `level = "system"`; odd, but valid today.
- **Changing the identity uses** (e.g. no "System decisions" heading, `all_dbs` without a system first). They already behave correctly with one repo (`_dbs_for` returns `[db]`, no mirror is created, no `delegate` ticket exists because only the system planner creates them); changing them would touch multi-repo behaviour for a cosmetic gain.
- **Rewording prompts now** (`$SYS_*` "system ADRs", "contract registry"). Prompts are a contract with the fake agent and custom prompts; the wording is harmless because the paths are the repo's own. Left to a later change.

## Consequences and risks

- **Contract:** no new `orch.toml` key, no key changes meaning, no result-file field, kind, event or placeholder changes.
- **Behaviour change (BREAKING, behaviour only):** a config whose system repo has `level = "repo"` next to other repos is now refused at load (exit 2) and on reload (kept previous config). Such a config already stranded system tickets, because no system role matched the repo level unless overridden. The implementation adds a `changed` fragment for it and an `added` fragment for single-repo mode.
- **Second system-level repo:** a multi-repo config with another `level = "system"` repo besides `C.system` now has `process_delegate` reject work packages targeted at it (`needs-human`). Before, the epic was created there with a repo role whose level never matched, i.e. stranded. No supported config changes behaviour.
- **Cosmetic in single-repo mode:** `state.decisions_text` heads the repo's own decisions "System decisions", and `$SYS_*` / `$SYSTEM_*` prompt text says "system ADRs" and "contract registry" for the repo itself. Harmless; rewording is out of scope.
- **Risk: a level-decision site is missed** and still routes to a system role. Mitigation: the single-repo end-to-end test (OpenSpec change from plan to archive) runs with no system roles defined and asserts that no ticket keeps an unmatched `role:` label.
- **Risk: a new site picks the wrong check.** Mitigation: the comment at `is_system_level` names the level/identity distinction.
- **Security:** no new subprocess, git operation, parsed field or plugin path. Routing to repo roles in single-repo mode uses the same prompts the overrides already used. A malformed workspace structure is refused before any work instead of stranding tickets. Requirement text: the epic's security-architect ticket.
- **No new dependency** (ADR-0004).
- **Affected docs and files** (by the implementation, not this ticket):
  - `docs/architecture.md`: a "Single-repo mode" paragraph next to "One loop iteration" (detection, the mapping table of Decision 2, the validation rule; the flow diagram's `system-plan` and the system roles apply to multi-repo mode only); the `config.py` row mentions `is_system_level` and the workspace-structure check.
  - `src/beads_orch/templates/orch.toml`: Decision 5.
  - **`docs/extending.md` needs no change:** no key, placeholder, event, kind or role contract changes, and `$SYSTEM_*` still means the configured system repo; section 4 ("Changing orch itself — with orch") already points to `orch init` for a single-repo config.
  - **`tests/fakes/agent` needs no change:** no prompt changes, and the repo roles used in single-repo mode (`plan`, `arch`, `security-arch`, `answer-opus`) use the same bundled prompts (and first lines) the fake already recognises.

## Implementation guidance

Work packages map to `openspec/changes/single-repo-mode/tasks.md`. Packages 2.2 (config load), 3.2 (`cmd_ask` creates tickets) and 3.5 (delegate target check, snapshot refresh via git) are `security-sensitive`; 4.3 and 4.4 are docs-only.

**1.1 — fixture** (`tests/conftest.py`): `make(plugin_files=(), extra_roles="", single=False)`; `single=True` creates one repo `app` (base `develop`) holding `orch.toml` with `system_repo = "app"`, `level = "repo"` and only the repo-level entries of `ROLES` plus `extra_roles`, and returns a `Workspace` whose `sys` is `app`; `Workspace.__init__` takes an optional system-repo path, default `root / "sys"`.

**2.1 — helper** (`config.py`): `is_system_level(db: str) -> bool` with the comment of Decision 2. No other module imports `C.system` for a level decision afterwards.

**2.2 — validation** (`config.py`, in `Config.load` right after `self.system = ...`):

```python
sysrepo = self.repos.get(self.system)
if isinstance(sysrepo, dict) and sysrepo.get("level", "repo") == "repo" and len(self.repos) > 1:
    raise ConfigError(
        f"orch.toml: system_repo '{self.system}' has level \"repo\": that is single-repo mode "
        f"and allows only one repo. Set level = \"system\" for '{self.system}' "
        "or remove the other repos."
    )
```

Tests (`tests/test_single_repo.py`): `workspace(single=True)` plus an appended `[repos.b]` (`path = "b"`, `level = "repo"`) → `orch status` exits 2, output names `app` and the fix, the fake `bd` call log has no write; in-process, a valid single-repo `Config` whose file is rewritten with `[repos.b]` → `reload_if_changed()` logs `config reload failed` and `C.repos` keeps only `app`.

**3.1–3.5 — routing** (`cli.py`, `kinds.py`, `state.py`, `gitops.py`): replace the eight comparisons as in Decision 2; import `is_system_level` from `.config`. Tests (single-repo workspace, fake agent): `orch plan "X"` → `role:plan`; `orch ask --answerer system` → one `role:answer-opus` question, stored `mirror` is `None`; `new_mitigations` → `role:plan`; a `"system": true` threat → `role:security-arch` in `app`; a general answer → "Document decision" with `role:arch`, recorded as "architect"; a role with `reference = "system"` leaves no `.orch-snapshot/app`; multi-repo: a delegate ticket with `repo:sys` gets `needs-human`, and `tests/test_flow.py` passes unchanged (still `role:system-plan`).

**4.1 / 4.2 — end to end** (`tests/test_single_repo.py`, `@pytest.mark.e2e`): OpenSpec change from `orch plan --change add-json-export` to the archive with no system roles (assertions of the `workspace-config` delta scenario); a legacy override config with `system-plan` at `level = "repo"` dispatches a hand-made `role:system-plan` ticket with `orch run --once`.

**4.5 — template** (Decision 5): `tests/test_init.py::test_single_repo_roles_all_repo_level` asserts none of the six roles is written and the output loads in single-repo mode (`not is_system_level(C.system)` after `C.load`).

**Error paths:** the mixed config is the only new error (exit 2 at start, logged and ignored on reload); a missing system repo entry is skipped by the check; routing never raises for a missing role, a ticket with an unconfigured role label simply stays undispatched as today.

## Migration

1. **Multi-repo workspaces:** nothing.
2. **Single-repo workspaces with the override block:** keep working (Decision 4); delete the block at their own pace.
3. **Mixed configs** (system repo `level = "repo"` next to other repos): set `level = "system"` on the system repo or remove the other repos, as the error says.
4. **This repo:** the override block stays in the tracked `orch.toml` until a release with this change is installed, because the running dispatcher rereads `orch.toml` from the main checkout and an older dispatcher still needs the overrides. Afterwards the block and its header comment are removed on a `chore/` branch (workflow follow-up, not a task of this change).

Rollback: `orch.toml` gains nothing an older orch would have to ignore; a single-repo config whose overrides were deleted needs the block back before an older orch runs it.
