# Proposal

## Why

- **The requirements file is too big to read and keeps growing.** On 2026-11-13 (develop `4e710b15`) `docs/security/security-requirements.md` has 499,658 bytes in 1,016 lines; its longest line has 10,688 characters. On 2026-11-01 (develop `1d519fbd`) it had 352,812 bytes: it grew by 147 KB in 12 days. It holds the "Requirement index" (620 lines, 51.6 KB: 577 `spec`, 24 `merged`, 19 `obsolete`), the REQ table (97 full rows, 282 KB) and 165.7 KB of prose outside the two tables, among them 59 "Requirement ↔ test mapping" paragraphs that each change's ADR task appends. Each full row is one Markdown table line with every lettered case on it: readable for an agent, not for a human. An agent that needs one requirement loads 500 KB.
- **"Security requirements only" is stated, not checked.** The threat-modelling requirement "The requirement table holds security requirements only" and the line "Functional, UX, logging, configuration-validation and correctness rules go to the OpenSpec specs" in the bundled `security-architect.md` exist, yet full rows state functional behaviour: REQ-237 (a reason string), REQ-243 (a `bd create` argument list and log text), REQ-248 (label sets). Only 10 of the 97 rows name an `R-` id themselves; 89 are named in a row of `risk-register.md` (207 rows), 8 in none. No test ties a row to a risk.
- **Every change edits the same file.** Both changes in flight edit it in their task 1.1 (`gate-selection`: REQ-169, REQ-175 and index lines REQ-745 to REQ-751; `debt-gate-test-migration`: index lines REQ-752, REQ-753). `container-engine` had base conflicts on about 10 tickets between 2026-10-31 and 2026-11-01, mostly in the shared security files (`beads-orch-cxfo`).
- **Splitting by hand loses text.** 11 of the 97 rows have extra `|` characters inside code spans, so a naive split at `|` cuts them.
- **The user asked on 2026-11-01** to clean the file, keep one file per requirement with a register for humans and agents, and add the code that keeps it consistent; the classification of the rows is to be confirmed by a human before files move, and the code is to sit behind a small interface a later requirements library (`beads-orch-rd84`) can generalise.

Candidates: beads-orch-0wzw

Coverage: beads-orch-0wzw partial: moving the behaviour of rows classified `functional` into the specs that should own it (task 4.3 files one backlog ticket per capability) and the same split for `risk-register.md`, `threat-model.md` and `dfd.md` remain

## What Changes

- **One file per requirement (REQ-754).** In the folder layout each requirement of class `security`, and each temporary `functional` one, is `<security_dir>/requirements/REQ-<n>.md`: a title line, header lines (class, risks, blocks release; optional spec, ADR, system requirement), a "Requirement" section and a "Security test cases" section with one list item per lettered case, prose wrapped at 100 characters.
- **A generated register (REQ-755).** `<security_dir>/requirements/README.md` has one table line per id of every class, in today's index format `| REQ-<n> | <class> | <where> |`, where `<where>` links the file for `security` and `functional`. `orch reqs index --write` writes it; `orch reqs index --check` exits 1 and prints each missing, extra, differing or duplicate line, ignoring line order. `.gitattributes` sets `merge=union` for it, so parallel tickets that each add a line merge cleanly.
- **Lookup (REQ-756).** `orch reqs show REQ-<n>` prints one requirement or its register line; `orch reqs list [--class C] [--grep TEXT]` prints register lines. Files only, no `bd` call, both layouts.
- **Migration (REQ-757).** `orch reqs split` turns a single `security-requirements.md` into the folder layout: ids, case letters and words stay; the prose outside the tables goes unchanged to `requirements/notes/history.md`; a stub file points to the register. It refuses an existing folder without `--force`.
- **Prompts name the layout (REQ-758).** A new prompt variable `$SECURITY_REQS` names `requirements/README.md` and `requirements/REQ-<n>.md` in the folder layout, or `security-requirements.md` otherwise. `tester.md`, `planner.md` and `security-architect.md` use it; in the folder layout the architect writes one file and one register line per new requirement and its notes into `requirements/notes/<ticket>.md`.
- **Security only, checked (REQ-759).** A `security` file names an `R-` id with a row in the risk register; a `functional` file names the ticket that moves it into a spec; a `spec`, `merged` or `obsolete` id has no file. `orch reqs index --check` and this repo's unit test report each violation.
- **Cleanup of this repo, with a human decision.** A security architect proposes a class for each of the 97 rows; a human confirms it; then the migration applies it.
- **Feature and docs.** A built-in Feature `security-requirements` (command `reqs`) with its page `docs/guide/how/security-requirements.md`; ADR-0177; R-216; the docs site navigation, `docs/architecture.md`, `docs/extending.md`, `docs/reference/prompts.md`; `added` and `changed` fragments.

New: the CLI command `orch reqs` (`index`, `show`, `list`, `split`), the prompt variable `$SECURITY_REQS`, the folder layout `<security_dir>/requirements/` (register `README.md`, `REQ-<n>.md`, `notes/`), the register class `functional`, the Feature `security-requirements`. No new `orch.toml` key, state field, result-file field, `orch-agent` command, hook event, Beads label or dependency.

Not breaking: a repo without `<security_dir>/requirements/README.md` keeps the single file, and every prompt renders as today. The `changed` fragment names this repo's new layout and the new prompt texts.

Order: the migration (task 4.3) must run on a develop where no change in flight still edits `docs/security/security-requirements.md`; on 2026-11-13 `gate-selection` and `debt-gate-test-migration` do. The human task 4.2 confirms this together with the classification.

Out of scope:
- Splitting `risk-register.md`, `threat-model.md` and `dfd.md` (later candidates with the same pattern; the code's item-kind interface is meant for them).
- Writing the behaviour of `functional` rows into specs; this change classifies them and files one backlog ticket per capability.
- The system repo's `SREQ-` file and `system-security-architect.md`: unchanged.
- A `reqs` command for agents in `orch-agent`: agents read the files directly, and the check prints the exact register line to add.
- Serialising parallel security tickets (`beads-orch-cxfo`).

## Capabilities

### New Capabilities

- `security-requirements`: the folder layout, the register, `orch reqs`, the migration, the layout-aware prompt variable and the security-only check (REQ-754 to REQ-759).

### Modified Capabilities

- `threat-modelling`: "The requirement table holds security requirements only", "The repo threat model is kept in four files" and "The architect prompt names the model files" name the folder layout and the register.
- `test-harness`: "Requirement ids of tests resolve" reads the register and the files.

## Impact

- Code: new `src/beads_orch/core/itemdocs.py` (pure text: item kind, parse and render an item file, the register, the single-file split, the checks); new `src/beads_orch/app/reqs.py` (files, layout detection, Feature); new `src/beads_orch/app/cli/reqs.py` (`orch reqs`); `src/beads_orch/app/cli/parser.py` (one registration call); `src/beads_orch/app/agents.py` (`$SECURITY_REQS`).
- Prompts: `tester.md`, `planner.md`, `security-architect.md` (first lines unchanged; the fake agent keeps writing the single file for a new repo).
- Repo content: `docs/security/requirements/` (the kept requirement files, `README.md`, `notes/history.md`), a stub `docs/security/security-requirements.md`, `.gitattributes`, `docs/index.md`.
- Tests: `tests/unit/test_req_index.py`, `tests/unit/test_prompts.py`, the docstrings of `tests/e2e/test_req_plan_coverage.py` and `tests/e2e/test_req106_foreign_ancestry.py`; new unit and integration tests for the module and the command.
