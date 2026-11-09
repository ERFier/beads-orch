# Proposal

## Why

- **Candidate `beads-orch-uko3` (found while working on `beads-orch-sctv.6`).** Two coverage readers in `gitops` read a proposal with `git show <rev>:<folder>/<name>`:
  - `_proposal_coverage`, the merge-gate check of the active pipeline proposal;
  - `change_proposal_text`, which `close-candidates` reads after the change merge.
- **`git show` on a tree exits 0 and prints its entry names.** Measured with git 2.56.0 on 2026-11-08 in a temporary repo: `git show HEAD:a/proposal.md`, where `a/proposal.md` is a directory holding an empty file named `Coverage: x full`, exits 0 and prints `tree HEAD:a/proposal.md`, an empty line and `Coverage: x full`. `COVERAGE_LINE_RE` matches that line. So a proposer can declare `Coverage: <id> full` as a file name below a directory `proposal.md/`. The `spec.md` next to it, which declares the remaining work, is never read. `close-candidates` then closes the candidate as fully covered.
- **The suggested fix, `git cat-file blob`, closes only half of the hole.** In the same repo `git cat-file blob HEAD:a/proposal.md` exits 128 (`bad file`). A symbolic link `b/proposal.md` whose target is the string `Coverage: y full` is a blob of mode `120000`, though. Both `git show` and `git cat-file blob` exit 0 on it and print `Coverage: y full`, which the pattern also matches. `git ls-tree` shows the mode of each entry: `040000 tree`, `120000 blob`, `100644 blob`.
- **A strict-xfail test pins the defect.** `tests/e2e/test_pipeline_propose.py::test_coverage_proposal_md_as_a_directory_fails_closed_with_real_git` expects the merge gate to stop such a proposal with `proposal coverage` and a `needs-human` label. Its `xfail` is removed with the fix.

**No saving is claimed.** The change costs one more `git` process per name read: `ls-tree` and then `cat-file blob` instead of one `show`. The merge gate reads at most two names per proposal, and `close-candidates` at most four (two folders).

Candidates: beads-orch-uko3

Coverage: beads-orch-uko3 full

## What Changes

- **Coverage readers read regular files only (REQ-676, new in `change-pipeline`).** One `gitops` helper reads `<folder>/<name>` at a commit or branch. It reads the entry with `git ls-tree`, and only an entry of mode `100644` or `100755` is read, with `git cat-file blob <oid>`. A tree, a symbolic link (`120000`) or a submodule (`160000`) is never read as text.
- **A present entry that is not a regular file fails closed.** The readers do not fall back to the next name in that case:
  - the merge gate (`_proposal_coverage`) stops the proposal with `proposal coverage not readable: <folder>/<name> is not a regular file`;
  - `change_proposal_text` returns None, so `close-candidates` counts every candidate as partial and closes none. This is the existing rule for an unreadable proposal.
  - A missing entry still falls through to the next name (`proposal.md`, then `spec.md`), and then to the archive folder, as today.
- **ADR-0150** records the read rule. It amends ADR-0026 Decision 10, which names `git show`.
- **Docs.** One sentence on the guide page `docs/guide/how/change-pipeline.md` and a `fixed` changelog fragment.

New: nothing. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, Beads label or dependency. The feature registrations stay unchanged.

Out of scope:
- **The `Candidates:` line of a hand-written proposal** (`gitops._hand_written`, ADR-0026 Decision 10, source 2). It reads the same way. A directory `proposal.md` could name ids there, but `close-candidates` closes an id only when `change_proposal_text` declares it fully covered. With this change that read fails closed, so nothing is closed. Moving it to the same helper is filed as a separate backlog item.
- **Other `git show <rev>:<path>` readers** (`pipeline._towncrier_paths`, `specs.py`, `containers.py`, `layers.py`). They read configuration or operator files, not proposal text that decides which candidates are closed.
- **Changing the `Coverage:` line grammar or `coverage_problem`.**

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `change-pipeline`: ADDED REQ-676 "Coverage readers read regular files only".

## Impact

- **Code:** `src/beads_orch/gitops.py`: a new private helper, `_proposal_coverage` and `change_proposal_text`.
- **Tests:**
  - unit: `tests/unit/test_pipeline_candidates.py`, with a fake `git` that gives each entry kind. Its existing fake learns `ls-tree` and `cat-file`, and its assertions stay.
  - integration: real git in a temporary repo for a tree, a symbolic link, a submodule entry and regular files, through both readers.
  - e2e: the strict `xfail` on `test_coverage_proposal_md_as_a_directory_fails_closed_with_real_git` is removed, and its comment then says what it checks.
- **Docs:** `docs/adr/0150-coverage-blob-read.md`, an amendment note in `docs/adr/0026-change-pipeline.md`, the REQ-676 index line and mapping in `docs/security/security-requirements.md`, `docs/guide/how/change-pipeline.md`, and a `fixed` changelog fragment.
- **Invariants:** none touched. The change adds only reading `git` calls (`ls-tree`, `cat-file`) as argument lists, with the folder checks the readers have today. No push, tag, branch move, merge or hook event is added.
