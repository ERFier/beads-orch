# Proposal

## Why

- **The requirements file is too big to read, for humans and for agents.** On 2026-11-01 (develop `d71dfb63`) `docs/security/security-requirements.md` has 359 KB in 660 lines; its longest line has 10,688 characters. Each requirement is one row of a Markdown table: `| ID | Requirement | Security test case | Blocks release |`, with every lettered case on that one line. Agents load the whole file to read one requirement; a human cannot read a row at all. The other files grow the same way: `threat-model.md` 948 KB, `risk-register.md` 195 KB, `dfd.md` 189 KB.
- **The rule "security requirements only" exists but nothing checks it.** threat-modelling's requirement "The requirement table holds security requirements only" was met once: 354 ids are index lines now (318 `spec`, 24 `merged`, 12 `obsolete`). Since then changes added rows again. Of the 97 full rows many state functional behaviour, not a security property: REQ-237 fixes a reason string, REQ-243 a `bd create` argument list and log text, REQ-248 the label sets of created tickets. The bundled `security-architect.md` describes requirements as "concrete, testable rules for the implementer", which invites such rows, and no test ties a row to a risk.
- **Parallel tickets conflict in the one file.** Every security ticket edits the same table. `container-engine` had base conflicts on about 10 tickets between 2026-10-31 and 2026-11-01, mostly in the shared security files (`beads-orch-cxfo`).
- **The user asked on 2026-11-01** to clean the file, keep one file per requirement with a register that humans and agents can look up, and add the code that keeps it efficient.

Candidates: beads-orch-0wzw

This change takes the candidate `beads-orch-0wzw` (security-docs-split) for the security requirements. The risk register, the threat model and the data-flow diagrams keep their files; splitting them follows the same pattern in later candidates.

## What Changes

- **One file per security requirement (REQ-488).** A repo that uses the folder layout keeps each requirement of class `security` (and each temporary `functional` one) in `<security_dir>/requirements/REQ-<n>.md`: a title line, short header fields (class, risks, spec, ADR, system requirement, blocks release), a "Requirement" section and a "Security test cases" section with the lettered cases as list items, lines wrapped for reading.
- **A generated register (REQ-489).** `<security_dir>/requirements/README.md` lists every id of every class on one line: id, class, title or target, and a link to its file. `orch reqs index --write` generates it from the files and the index of moved ids; `orch reqs index --check` exits non-zero and names each difference. The check ignores the order of lines, so `merge=union` for the register lets parallel tickets add requirements without a conflict.
- **Lookup (REQ-490).** `orch reqs show REQ-<n>` prints one requirement (or its register line for a moved id), `orch reqs list [--class C] [--grep TEXT]` prints matching register lines. Both read files only, no `bd` call, and work in any repo of the workspace (`--repo`).
- **Migration (REQ-491).** `orch reqs split` turns a single `security-requirements.md` into the folder layout without losing anything: ids, case letters and words stay; only line breaks and the table form change. It refuses to overwrite an existing folder without `--force` and leaves a short stub file that points to the register.
- **Prompts name the layout in use (REQ-492).** A new prompt variable `$SECURITY_REQS` names the register and the folder in the folder layout, or `security-requirements.md` in the single-file layout. The tester, planner, security-architect and system-security-architect prompts use it; the security architect writes one new file per requirement and runs `orch reqs index --write`. The architect prompt says that functional behaviour belongs into the spec, not into a requirement.
- **Security only, checked (REQ-493).** In the folder layout, every file of class `security` names at least one `R-` id of the repo's risk register; a file of class `functional` names the ticket that moves it into a spec. A unit test in this repo checks both, plus the existing id resolution, on the folder.
- **Cleanup in this repo, with a human decision.** A security-architect ticket proposes a class for each of the 97 rows (`security` with its R-ids, `spec` with the capability and requirement that already state it, `merged`, `obsolete`, or `functional` with a candidate that moves it into a spec). A human task confirms the list before the migration ticket applies it.
- **Docs.** ADR-0094; `docs/security/threat-model.md` (list of files); the docs-site navigation; `docs/extending.md` and `docs/architecture.md` (`orch reqs`, the layout); the security docs (REQ-488 to REQ-493 in the register, R-199); `added` and `changed` fragments.

New: the CLI commands `orch reqs index|show|list|split`, the prompt variable `$SECURITY_REQS`, the folder layout `<security_dir>/requirements/` with `README.md`, the register classes `security`, `spec`, `merged`, `obsolete`, `functional`. No new `orch.toml` key, state field, result-file field, hook event, Beads label or dependency.

Not breaking: a repo without `<security_dir>/requirements/` keeps the single file, and every prompt names it as today. The `changed` fragment notes this repo's new layout and the new prompt texts.

Order: the migration ticket must run on a base where no change in flight still edits `security-requirements.md`. On 2026-11-01 `container-engine` (in flight) and `rank-overlap` (task 1.1) add lines to it; plan this change after both merged, or the migration ticket merges the base first and re-runs `orch reqs split --force` on it.

Out of scope:
- Splitting `risk-register.md`, `threat-model.md` and `dfd.md` (later candidates; the same register pattern).
- Moving the functional rows' behaviour into specs. This change only classifies them and files one candidate per capability.
- Serialising parallel security tickets (`beads-orch-cxfo`); per-file requirements and the union register remove the conflicts this change can remove.

## Capabilities

### New Capabilities

- `security-requirements`: the folder layout, the register, `orch reqs`, the migration, the layout-aware prompt variable and the security-only check (REQ-488 to REQ-493).

### Modified Capabilities

- `threat-modelling`: "The requirement table holds security requirements only" and "The repo threat model is kept in four files" name the folder layout; "The architect prompt names the model files" names the register and the folder.
- `test-harness`: "Requirement ids of tests resolve" reads the register and the files in the folder layout.

## Impact

- Code: new `src/beads_orch/reqdocs.py` (parse the single file, read and write requirement files, build and check the register); `src/beads_orch/cli.py` (`orch reqs`); `src/beads_orch/agents.py` (`$SECURITY_REQS`).
- Prompts: `tester.md`, `planner.md`, `security-architect.md`, `system-security-architect.md` (first lines unchanged; the fake agent's role recognition is unaffected; its system-model step keeps writing the four files of a new repo).
- Repo content: `docs/security/requirements/` (about 97 files or fewer after the cleanup, plus `README.md`), a stub `docs/security/security-requirements.md`, `.gitattributes` (`docs/security/requirements/README.md merge=union`).
- Tests: `tests/unit/test_req_index.py` (folder layout), new unit tests for `reqdocs` and `orch reqs`, the docstring of `tests/e2e/test_req_plan_coverage.py`, `tests/unit/test_prompts.py`.
