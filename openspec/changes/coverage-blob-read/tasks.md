# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADR number ADR-0150;
- REQ-676 (ADDED in `change-pipeline`).

Where the tests go:
- **Unit:** the readers called directly with a fake `git` (`monkeypatch.setattr(gitops, "git", …)`), in `tests/unit/test_pipeline_candidates.py`.
- **Integration:** real git in a temporary repo, to show what `ls-tree` and `cat-file` really print for each entry kind, in a new `tests/integration/test_req_coverage_read.py`.
- **e2e:** no new test. The existing strict-xfail test loses its marker.

No test may call a real model or a real `bd`. Requirement tests are named `test_req676_…`. No existing test is weakened or removed.

Task order:
- 2.1 depends on 1.1.
- 2.2 depends on 2.1.
- 3.1 depends on 2.1.
- 4.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0150-coverage-blob-read.md` and the amendment note in ADR-0026.
  - The ADR records design Decisions 1–3 with their rejected alternatives, the invariants and the risks. It states the measured facts of the proposal's Why: `git show` on a tree and on a symbolic link exits 0 and prints text the coverage pattern matches, and `git cat-file blob` refuses only the tree.
  - It names the candidate `beads-orch-uko3` (full) and REQ-676.
  - Amendment note in ADR-0026 Decision 10, at "read with `git show <rec.commit>:<path>`": the coverage read of `close-candidates` reads regular files only (ADR-0150); the `Candidates:` line read is unchanged.
  - In `docs/security/security-requirements.md`, add the REQ-676 index line (class `spec`, `change-pipeline: Coverage readers read regular files only`) and a mapping sentence: REQ-676 ↔ `tests/unit/test_pipeline_candidates.py`, `tests/integration/test_req_coverage_read.py` and `tests/e2e/test_pipeline_propose.py::test_coverage_proposal_md_as_a_directory_fails_closed_with_real_git`; implementation status **planned**. No risk is added, because the change narrows what untrusted proposal text can declare and adds only reading `git` calls.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0150` and the areas `pipeline` and `security`.
  - Files: `docs/adr/0150-coverage-blob-read.md`, `docs/adr/0026-change-pipeline.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Readers

- [ ] 2.1 Read coverage text only from regular files.
  - Add the private helper `_tree_file(cwd, rev, path)` to `src/beads_orch/gitops.py` (design Decision 1). It returns absent, not-a-file or the text. It runs `git ls-tree -z --full-tree <rev> -- <path>` and, only for one record with that exact path, mode `100644` or `100755`, type `blob` and an object id that fullmatches `OID_RE`, `git cat-file blob <oid>`. `OSError` and a non-zero exit count as absent.
  - `_proposal_coverage`: per name, absent → next name; not-a-file → return `proposal coverage not readable: <folder>/<name> is not a regular file` (path through `approval.clean`); text → `coverage_problem` as today. Keep the final `coverage not declared` fallback (design Decision 2).
  - `change_proposal_text`: in `read(where)`, absent → next name; not-a-file → the whole function returns None without trying the archive folder; text → return it. Update both docstrings to name ADR-0150.
  - Unit tests in `tests/unit/test_pipeline_candidates.py`:
    - Teach the fake `git` of the existing archive test (`change_proposal_text` with `tree`) to answer `ls-tree` per path and `cat-file blob` per object id, with the same files. Its assertions stay unchanged.
    - `test_req676_entry_kinds`, parametrized over the `ls-tree` records `040000 tree`, `120000 blob`, `160000 commit`, `100644 blob`, `100755 blob`, no record, and a record for another path: `_tree_file` gives not-a-file, not-a-file, not-a-file, text, text, absent, absent; `cat-file` runs only for the two regular modes.
    - `test_req676_merge_gate_stops_on_non_regular`: `_proposal_coverage` with a non-regular `proposal.md` and a valid partial `spec.md` returns the `not readable` message and never reads `spec.md`.
    - `test_req676_close_candidates_counts_partial`: `change_proposal_text` returns None for a non-regular `proposal.md`, does not list the archive folder, and `_close_candidates` closes nothing.
    - Extend an existing fallback case to show that a missing `proposal.md` still reads `spec.md`.
  - Files: `src/beads_orch/gitops.py`, `tests/unit/test_pipeline_candidates.py`.
  - Verify (unit): the new and the existing candidate tests pass.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_candidates.py tests/unit/test_app_merge_specs.py tests/unit/test_pipeline_state.py`

- [ ] 2.2 Show the read rule against real git and lift the strict xfail.
  - New `tests/integration/test_req_coverage_read.py`, `test_req676_real_git_entry_kinds`, parametrized: in a temporary repo, commit a folder with (a) a directory `proposal.md/` holding a file `Coverage: a1 full`, (b) a symbolic link `proposal.md` → `Coverage: a1 full`, (c) a submodule entry `proposal.md` (`git update-index --add --cacheinfo 160000,<oid>,<path>`), (d) a regular `proposal.md`, (e) an executable regular `proposal.md`, (f) only `spec.md`. Point `gitops.repo_path` at the repo and call `_proposal_coverage` and `change_proposal_text` for the commit. (a)–(c) give the `not readable` message and None; (d)–(f) give the text.
  - Remove the `@pytest.mark.xfail(strict=True, …)` marker from `tests/e2e/test_pipeline_propose.py::test_coverage_proposal_md_as_a_directory_fails_closed_with_real_git`. Correct its comment: `spec.md` is not read, and the gate stops on the directory (design Decision 2). The assertions stay unchanged.
  - Files: `tests/integration/test_req_coverage_read.py`, `tests/e2e/test_pipeline_propose.py`.
  - Verify (integration, e2e): both files pass, with the e2e test passing without the marker.
  - Gate: `python -m pytest -q tests/integration/test_req_coverage_read.py tests/e2e/test_pipeline_propose.py`

## 3. Docs

- [ ] 3.1 Update the guide page and add the changelog fragment.
  - Add one sentence to `docs/guide/how/change-pipeline.md`: the coverage of a proposal is read only from a regular `proposal.md` or `spec.md` file; a directory, symbolic link or submodule with that name stops the merge gate and leaves the candidates open. Link ADR-0150 under the page's details.
  - Add `changelog.d/+<ticket>.fixed.md`, where `<ticket>` is this task's ticket id: a directory or symbolic link named `proposal.md` no longer counts as a coverage declaration; the merge gate stops the proposal and `close-candidates` closes nothing.
  - Files: `docs/guide/how/change-pipeline.md`, `changelog.d/+<ticket>.fixed.md`.
  - Verify (unit): the mechanism-guide and docs-site checks pass, and the changelog draft builds.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py && towncrier build --draft --version 0.0.0`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate coverage-blob-read --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate coverage-blob-read --strict`

## Workflow follow-up

- After the release, check the next change merged through the pipeline: its `close-candidates` step closes its fully covered candidates as before (`orch pipeline` shows `closed <n> candidates`). If it closes none for a regular `proposal.md`, file a bug with the run id.
