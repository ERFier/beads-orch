# ADR-0150: Coverage readers read proposal text only from regular files

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-uko3` (coverage: full) · Ticket `beads-orch-b1qdx.3` · Spec `openspec/changes/coverage-blob-read` · Capability `change-pipeline` (ADDED REQ-676) · Amends [ADR-0026](0026-change-pipeline.md) Decision 10 · Builds on [ADR-0119](0119-target-architecture.md) (layers) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

**Two readers decide candidate coverage from proposal text** (candidate `beads-orch-uko3`, found while working on `beads-orch-sctv.6`). Both live in `src/beads_orch/gitops.py` and read `proposal.md`, then `spec.md`, with `git show <rev>:<folder>/<name>`:

- `_proposal_coverage(db, tid, s, branch)`, called by `app/merge.py` before the merge of the active pipeline proposal. It checks the first name that exits 0 with `coverage_problem`; with no readable name it fails closed with `coverage not declared for …`.
- `change_proposal_text(db, entry)`, called by `close-candidates` ([ADR-0026](0026-change-pipeline.md) Decision 10) through `candidate_coverage(change_proposal_text(...), ids)`. It reads the change folder at `entry.commit` and then the newest `openspec/changes/archive/<date>-<name>` folder. None means "unreadable", and every candidate then counts as partial.

The proposer writes the folder, and agent output is untrusted data (AGENTS.md). The merge gate is the check that keeps a proposer from declaring more coverage than the change has.

**Measured facts** (git 2.56.0, 2026-11-08, a temporary repo):

- **A tree.** `git show HEAD:a/proposal.md`, where `a/proposal.md` is a directory holding an empty file named `Coverage: x full`, exits 0 and prints `tree HEAD:a/proposal.md`, an empty line and the entry name `Coverage: x full`. `COVERAGE_LINE_RE` matches that line. So a proposer can declare `Coverage: <id> full` as a file name below a directory `proposal.md/`; the `spec.md` next to it, which declares the remaining work, is never read, and `close-candidates` closes the candidate as fully covered.
- **A symbolic link.** A link `b/proposal.md` (mode `120000`) whose target is the string `Coverage: y full` is a blob. Both `git show HEAD:b/proposal.md` and `git cat-file blob HEAD:b/proposal.md` exit 0 and print `Coverage: y full`, which `COVERAGE_LINE_RE` also matches.
- **`git cat-file blob` refuses only the tree**: `git cat-file blob HEAD:a/proposal.md` exits 128 (`bad file`). So the fix the candidate suggests closes only half of the hole.
- **`git ls-tree` tells every kind apart**: it prints `<mode> <type> <oid>\t<path>`, for example `040000 tree`, `120000 blob`, `100644 blob`, and `160000 commit` for a submodule.

A strict-xfail test pins the defect: `tests/e2e/test_pipeline_propose.py::test_coverage_proposal_md_as_a_directory_fails_closed_with_real_git` expects the merge gate to stop such a proposal with `proposal coverage` and the label `needs-human`.

**No saving is claimed.** The change costs one more `git` process per name read.

Goals: both coverage readers read text only from a regular file in the git tree; a present `proposal.md` or `spec.md` that is not a regular file fails closed in both readers; the strict-xfail e2e test passes without its marker.

Non-goals (out of scope):

- The `Candidates:` line reader `gitops._hand_written` ([ADR-0026](0026-change-pipeline.md) Decision 10, source 2). It keeps `git show`; see Decision 3. Moving it to the same helper is a separate backlog item.
- Other `git show <rev>:<path>` readers (`pipeline._towncrier_paths`, `specs.py`, `containers.py`, `layers.py`): they read configuration or operator files, not proposal text that decides which candidates are closed.
- Any change to the `Coverage:` line grammar, `coverage_problem` or `candidate_coverage`.

## Decision

### Decision 1: Read an entry through `ls-tree` and its mode, then `cat-file blob` by object id

A new private helper in `gitops`, `_tree_file(cwd, rev, path)`, returns one of three results: absent, not a regular file, or the text. It runs `git ls-tree -z --full-tree <rev> -- <path>` as an argument list:

- no output, or a non-zero exit, means absent;
- exactly one record whose path equals `path`, whose mode is `100644` or `100755` and whose type is `blob`, is read with `git cat-file blob <oid>`, where `<oid>` must fullmatch `OID_RE`, and decoded as `git show` output is decoded today;
- any other mode or type (`040000 tree`, `120000` symbolic link, `160000 commit`), or a record that does not parse, means not a regular file;
- an `OSError`, or a non-zero exit of `cat-file`, counts as absent, as an `OSError` of `git show` does today.

`--full-tree` makes the path relative to the root of the tree whether `cwd` is the git dir (`ref_dir`, the merge gate) or the main checkout (`repo_path`, `close-candidates`).

Rejected:

- **`git cat-file blob <rev>:<path>` alone**, as the candidate suggests. It refuses a tree, but a symbolic link is a blob and its target string is printed (measured above).
- **`git cat-file -t <rev>:<path>`, then `git show`.** It costs the same two processes and has the same symbolic-link gap, because the type of a link is `blob`.
- **`git cat-file --batch` with a mode format.** It needs stdin handling for a single read, which no other reader in `gitops` has, and saves no process over `ls-tree` plus `cat-file blob`.

### Decision 2: A present entry that is not a regular file stops the read; a missing one falls through

When `proposal.md` (or `spec.md`) exists in the tree but is not a regular file, neither reader goes on to the next name or to the archive folder:

- `_proposal_coverage` returns `proposal coverage not readable: <folder>/<name> is not a regular file`, with the path passed through `approval.clean`, so `app/merge.py` holds the proposal with kind `proposal` and the ticket gets `needs-human`;
- `change_proposal_text` returns None, the existing "unreadable" result, so `candidate_coverage` counts every id as partial and `close-candidates` closes none.

A missing entry (absent) falls through as today: `proposal.md` → `spec.md` → (for `change_proposal_text`) the archive folder.

Rejected: **treat a non-regular entry as absent and fall back to `spec.md`.** That lets the proposer pick which file the gate reads through the tree's shape. The e2e test expects the stop even though its `spec.md` holds a valid partial declaration.

### Decision 3: The helper serves only the two coverage readers

Only `_proposal_coverage` and `change_proposal_text` move to the helper. `_hand_written` keeps `git show`, because a wrong `Candidates:` line cannot close a candidate once `change_proposal_text` fails closed: `close-candidates` closes an id only when the coverage read declares it fully covered. It is filed as backlog so that all proposal reads share one rule later.

Rejected: **move every `git show <rev>:<path>` in the package to the helper.** The other readers read configuration (`pyproject.toml`, compose files, marker files) the operator controls; that is outside this candidate.

### What this amends

[ADR-0026](0026-change-pipeline.md) Decision 10 names `git show <rec.commit>:<path>` for the proposal read. The coverage read of `close-candidates` and of the merge gate now reads regular files only, via `git ls-tree` and `git cat-file blob`; the `Candidates:` line read is unchanged. ADR-0026 carries an amendment note.

## Requirements

| Id | Requirement | Capability | Delta |
|----|-------------|------------|-------|
| REQ-676 | Coverage readers read regular files only | change-pipeline | ADDED |

New contract surface: the hold reason `proposal coverage not readable: <folder>/<name> is not a regular file` (merge gate, `needs-human`). No new `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, kind, Beads label, metadata key, prompt placeholder or dependency; the feature registrations stay unchanged.

## Invariants

- **No push, branch moves only through `merge_into`, tags:** untouched. The change adds two reading `git` subcommands, `ls-tree` and `cat-file blob`, run as argument lists (no `shell=True`) with the folder checks the readers have today (no leading `/` or `-`, no `..` part). The path comes after `--`, and the object id is checked against `OID_RE` before it is used as an argument.
- **Hooks never stop the loop:** no hook event is added.
- **Agent output is untrusted data:** strengthened. The shape of the tree a proposer commits can no longer turn file names or link targets into coverage declarations.
- **Fail closed:** both readers keep their existing fail-closed results (`coverage not declared for …`, None) and add a more specific one for a non-regular entry.
- **Layers ([ADR-0119](0119-target-architecture.md)):** the helper stays in `gitops`, next to its two callers; no new module and no new import.

## Consequences and risks

- **One more `git` process per read.** `ls-tree` plus `cat-file blob` replaces `show`. The merge gate runs at most four processes per proposal (two names) and `close-candidates` at most eight (two names, two folders). No saving is claimed.
- **A proposal committed as an executable file (`100755`) still counts.** Git records the mode; the text is the same, so it is accepted.
- **Hand-written proposals that are symbolic links stop counting as full.** A human who links `proposal.md` to another file gets every candidate as partial, and a pipeline proposal with such a link is held at the merge gate. This is fail-closed; the guide sentence in `docs/guide/how/change-pipeline.md` says so.
- **The `Candidates:` line can still be read from a tree listing** by `_hand_written`. It cannot close anything on its own (Decision 3); the backlog item removes the gap.
- **Security:** closes a way for a proposer to declare coverage it does not have (REQ-676). The index line and mapping of REQ-676 in `docs/security/security-requirements.md` are the security architect's ticket; no risk id and no STRIDE row are added here.

## Implementation guidance

Order (from `openspec/changes/coverage-blob-read/tasks.md`):

1. **Helper and readers** — `src/beads_orch/gitops.py`:
   - `_REGULAR_MODES = frozenset({"100644", "100755"})` and a sentinel `NOT_REGULAR = object()` (or a small `enum`), so that `_tree_file(cwd: Path | str, rev: str, path: str) -> str | None | object` returns the text, `None` (absent) or `NOT_REGULAR`.
   - `_tree_file` runs `git("ls-tree", "-z", "--full-tree", rev, "--", path, cwd=cwd, check=False)`; empty stdout or a non-zero exit → `None`; split on `"\0"`, drop the empty tail; exactly one record of the form `<mode> <type> <oid>\t<path>` with the record path equal to `path`, mode in `_REGULAR_MODES`, type `blob` and `OID_RE.fullmatch(oid)` → `git("cat-file", "blob", oid, cwd=cwd, check=False)`, returning its stdout (`""` when empty) on exit 0 and `None` otherwise; anything else → `NOT_REGULAR`. `OSError` from either call → `None`.
   - `_proposal_coverage`: for each name, `t = _tree_file(ref_dir(db), branch, f"{folder}/{name}")`; `NOT_REGULAR` → return `"proposal " + approval.clean(f"coverage not readable: {folder}/{name} is not a regular file")`; text → `coverage_problem` as today; `None` → next name; the final fail-closed line is unchanged.
   - `change_proposal_text`: in `read(where)`, `NOT_REGULAR` → stop the whole read and return None (no next name, no archive folder); text → return it; `None` → next name. The archive lookup is unchanged.
   - Tests: `tests/unit/test_pipeline_candidates.py` (its fake `git` learns `ls-tree` and `cat-file`; one case per entry kind: `100644`, `100755`, `040000 tree`, `120000`, `160000 commit`, absent; existing assertions stay); `tests/integration/` with real git in a temporary repo for a tree, a symbolic link, a submodule entry and regular files through both readers (REQ-676 scenarios).
2. **E2E** — remove the strict `xfail` on `tests/e2e/test_pipeline_propose.py::test_coverage_proposal_md_as_a_directory_fails_closed_with_real_git` and let its comment say what it checks.
3. **Docs** — one sentence in `docs/guide/how/change-pipeline.md` (regular files only; a symbolic link or directory `proposal.md` counts as partial or is held), a `fixed` changelog fragment, and the REQ-676 index line and mapping (security architect).

Error paths:

- `ls-tree` fails, prints nothing, or raises `OSError` → absent (fall through).
- More than one record, a record path that differs from `path`, a malformed record, or an object id that does not fullmatch `OID_RE` → not a regular file (fail closed, no fallback).
- `cat-file blob` fails or raises `OSError` → absent, as an `OSError` of `git show` today.
- No new exception type escapes either reader.

## Migration

None. Proposals that are regular files read exactly as before. No `orch.toml`, state or result-file change; workspaces need no action.

Rollback: an older orch reads with `git show` again; nothing on disk changes format.
