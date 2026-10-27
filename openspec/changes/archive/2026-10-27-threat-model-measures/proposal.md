# Proposal

## Why

- **Three accepted risks have cheap measures.** The threat-model-scope re-rating (`beads-orch-mz64.15`, 2026-10-26, under ADR-0044) left R-88, R-118 and R-143 outside the band (L ≤ 2 and I ≤ 2). The user accepted them on 2026-10-26. The register names one optional measure for each, filed as candidates `beads-orch-04xt`, `beads-orch-u1nr` and `beads-orch-328c`.
- **R-88 (L1/I3): files orch loads merge without a human unless the operator lists them.** Under `require_approval = "policy"`, the rules name the ADR, security and schemas directories and `orch.toml` (ADR-0024 Decision 2). They do not name the `[plugins] files` that `hooks.load_plugins` imports at startup, or the `prompts_dir` that `Config.prompt` reads for every agent run. Such a change merges without a human when its score stays below the threshold and `paths` does not name the file. Today only the recommended `paths` patterns in `docs/extending.md` (REQ-131 (d)) cover them.
- **R-118 (L2/I3): an agent can close a pipeline human task.** The `human:<name>` step waits until its ticket is closed (`pipeline._human`), and a held run resumes when its hold ticket is closed (`pipeline._check_hold`). Any agent with `bd` can close either ticket. The lifecycle guard (REQ-20) covers only the run's own ticket. A release or deploy can then go ahead without the human check it was configured to wait for. Beads history shows the close afterwards, but nothing stops it.
- **R-143 (L1/I3): the human cannot see which commit `orch approve` binds.** `orch approve` stores the branch tip it reads at that moment (ADR-0030 Decision 2). Its output lines and `orch pending` do not show the tip, so a commit that lands between the human's review and the command goes unnoticed. ADR-0030 fixes these output lines, so showing the tip needs an amendment.
- **Not measured:** how often each risk would happen. No requirement depends on a frequency. The change claims no saving.

This change takes the candidates `beads-orch-04xt`, `beads-orch-u1nr` and `beads-orch-328c`.

Candidates: beads-orch-04xt, beads-orch-u1nr, beads-orch-328c

## What Changes

- **A built-in rule for loaded files (R-88).** With `"policy"`, a merge needs a human when its diff touches a configured `[plugins] files` entry or a file below `prompts_dir`, whatever `paths` says. Both are resolved from the directory of `orch.toml` and count only in the repo that contains them. The rule is shown as `loaded-file:<path>`, and the files count as contract files in the score. `require_approval = true` and `false` do not change.
- **The approved tip is shown (R-143).** `orch approve` prints the first 12 hex characters of the tip it binds: `<id>: approved at <tip12>; orch run merges it at its next pass.` The `already approved` line and the approval line of `orch status` and `orch pending` name the stored tip the same way. `orch pending` also shows, for every waiting row, the tip that `orch approve` would bind now. ADR-0030's output lines are amended.
- **A pipeline close during an agent run needs a confirmation (R-118).** orch records when each agent run of the running `orch run` starts and ends. A waited-on pipeline ticket (the human task of a waiting `human:` step, or the hold ticket of a held run) can be closed while an agent run is running, before this `orch run` started, or at a time orch cannot read. In each of these cases the pipeline does not advance or resume. It waits, logs once, notifies once, and names the ticket and `orch pipeline resume <repo>`. `orch pipeline resume` is refused inside agent runs (REQ-159), so a human confirms the close with it. A close outside every agent run works as today.

New state field: `close_check` in the pipeline entry of each repo in `state.json`, `null` or `{"ticket", "state"}`; entries without it read as `null`. No new `orch.toml` key, result-file field, journal field, hook event, kind, label, placeholder, CLI command or dependency. `tests/fakes/` does not change: both fakes already write `closed_at`. Not BREAKING for `orch.toml`, `state.json` or result files. The output lines of `orch approve`, `orch pending` and `orch status` change.

Out of scope:
- Built-in rules for `AGENTS.md`/`CLAUDE.md`, role notes, `.gitattributes`, `tests/fakes/**`, CI files, gate scripts and `[plugins] modules`. They stay with the recommended `paths` patterns (R-88 keeps its rating for them). A module name resolves through `sys.path`, not through a path in the repo.
- Binding `orch approve` to a tip the human gives (`orch approve <id>@<tip>`). That would be a new CLI form; the displayed tip lets the human compare without it.
- Reopening a closed pipeline ticket, and guarding pipeline tickets other than the waited-on human task and hold ticket (proposal, plan and ranking tickets are agent-run tickets with their own checks).
- Changing this repo's `require_approval = false`.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `merge-approval`: a built-in `loaded-file` rule under `"policy"`; `orch approve`, `orch pending` and `orch status` show the tip.
- `change-pipeline`: the close of a waited-on human task or hold ticket during an agent run waits for `orch pipeline resume`.

## Impact

- **Code:** `approval.py` (the `loaded` entries of `Policy`, the `loaded-file` rule in `decide`, `RULES`); `cli.py` (`cmd_approve`, `cmd_pending`, `_approved_text`); `agents.py` (a lock-protected record of agent-run intervals of this process, and a read-only query `ran_during(t)`); `pipeline.py` (the close check in `_human` and `_check_hold`, `close_check` in the entry, the `resume` request confirms it).
- **Tests:** offline. Unit tests in `tests/unit/test_approval_decide.py`, `tests/unit/test_config_approval.py`, `tests/unit/test_agents.py`, `tests/unit/test_step_kinds.py`, `tests/unit/test_pipeline_hold.py` and `tests/unit/test_pipeline_state.py`. Integration tests in `tests/integration/test_approve_records.py`, `tests/integration/test_approval_show.py` and `tests/integration/test_pipeline_cli.py`. No e2e test. `tests/fakes/` does not change.
- **Docs:** ADR-0047 and its line in `docs/decisions.md`; `docs/extending.md` (approval policy rules, pipeline `human:` steps and holds); `docs/architecture.md` (approval rules, pipeline step); `docs/security/threat-model.md` (R-88, R-118 and R-143 rows, STRIDE AP8, CP27 and SC10, the requirement index); one `added` and one `changed` changelog fragment.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stop the loop are untouched. The new rule only makes more merges wait for a human. The close check only makes the pipeline wait longer. Neither moves a branch or skips an approval.
