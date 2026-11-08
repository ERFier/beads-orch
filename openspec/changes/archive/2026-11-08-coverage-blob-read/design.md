# Design

## Context

Candidate coverage (`Coverage: <id> full` or `Coverage: <id> partial: <rest>`) is read from proposal text in two places of `src/beads_orch/gitops.py`:

- `_proposal_coverage(db, tid, s, branch)` is called by `app/merge.py` before the merge of the active pipeline proposal. For `proposal.md`, then `spec.md`, it runs `git show <branch>:<folder>/<name>` in `ref_dir(db)`. It checks the first name that exits 0 with `coverage_problem`. With no readable name it fails closed with `coverage not declared for …`.
- `change_proposal_text(db, entry)` is called by `close-candidates` (`pipeline.py`, `candidate_coverage(change_proposal_text(...), ids)`). It reads the same two names at `entry.commit`, in the change folder and then in the newest `openspec/changes/archive/<date>-<name>` folder. None means "unreadable", and every candidate then counts as partial.

`git show <rev>:<path>` prints a tree as a listing and a symbolic link as its target string, and exits 0 for both. Measured with git 2.56.0 (proposal "Why"): a directory `proposal.md/` holding a file named `Coverage: x full`, and a symbolic link `proposal.md` → `Coverage: y full`, both give text that `COVERAGE_LINE_RE` matches. `git cat-file blob` refuses the tree but prints the symbolic link. `git ls-tree <rev> -- <path>` prints `<mode> <type> <oid>\t<path>` and tells all kinds apart.

The proposer writes the folder, and its output is untrusted (AGENTS.md). The merge gate is the check that keeps a proposer from declaring more coverage than the change has.

## Goals / Non-Goals

Goals:
- Both coverage readers read text only from a regular file in the git tree.
- A present `proposal.md` or `spec.md` that is not a regular file fails closed in both readers.
- The strict-xfail e2e test passes without its marker.

Non-goals:
- The `Candidates:` line reader `_hand_written` (proposal "Out of scope"; filed as backlog).
- Other `git show` readers of configuration files.
- Any change to the coverage grammar, `coverage_problem` or `candidate_coverage`.

## Decisions

### Decision 1: Read an entry through `ls-tree` and its mode, then `cat-file blob` by object id

A new private helper in `gitops`, `_tree_file(cwd, rev, path)`, returns one of three results: absent, not a regular file, or the text. It runs `git ls-tree -z --full-tree <rev> -- <path>` as an argument list:
- no output, or a non-zero exit, means absent;
- exactly one record whose path equals `path` and whose mode is `100644` or `100755`, with type `blob`, is read with `git cat-file blob <oid>`, where `<oid>` must fullmatch `OID_RE`, and decoded as `git show` is decoded today;
- any other mode or type (`040000 tree`, `120000` symbolic link, `160000 commit`) means not a regular file;
- an `OSError` or a non-zero exit of `cat-file` counts as absent, as an `OSError` of `git show` does today.

`--full-tree` makes the path relative to the root of the tree whether `cwd` is the git dir (`ref_dir`) or the main checkout (`repo_path`).

Rejected:
- `git cat-file blob <rev>:<path>` alone, as the candidate suggests. It refuses a tree, but a symbolic link is a blob and its target string is printed (measured, proposal "Why").
- `git cat-file -t <rev>:<path>`, then `git show`. It costs the same two processes and has the same symbolic-link gap, because the type of a link is `blob`.
- `git cat-file --batch` with a mode format. It needs stdin handling for a single read, which no other reader in `gitops` has, and saves no process over `ls-tree` plus `cat-file blob`.

### Decision 2: A present entry that is not a regular file stops the read; a missing one falls through

When `proposal.md` exists in the tree but is not a regular file, neither reader goes on to `spec.md` or to the archive folder:
- `_proposal_coverage` returns `proposal coverage not readable: <folder>/<name> is not a regular file`, with the path through `approval.clean`, so `app/merge.py` holds the proposal with kind `proposal` and the ticket gets `needs-human`;
- `change_proposal_text` returns None, the existing "unreadable" result, so `candidate_coverage` counts every id as partial and `close-candidates` closes none.

A missing entry (absent) falls through as today: `proposal.md` → `spec.md` → (for `change_proposal_text`) the archive folder.

Rejected: treat a non-regular entry as absent and fall back to `spec.md`. That lets the proposer pick which file the gate reads through the tree's shape. The e2e test expects the stop even though its `spec.md` holds a valid partial declaration.

### Decision 3: The helper serves only the two coverage readers

Only `_proposal_coverage` and `change_proposal_text` move to the helper. `_hand_written` keeps `git show`, because a wrong `Candidates:` line cannot close a candidate once `change_proposal_text` fails closed. It is filed as backlog so that all proposal reads share one rule.

Rejected: move every `git show <rev>:<path>` in the package to the helper. The other readers read configuration (`pyproject.toml`, compose files, marker files) the operator controls, and that is outside this candidate.

## Invariants

- **No push, branch moves only through `merge_into`, hooks never stop the loop:** untouched. The change adds two reading `git` subcommands, `ls-tree` and `cat-file blob`, run as argument lists with the folder checks that exist today (no leading `/` or `-`, no `..` part). The path comes after `--`, and the object id is checked against `OID_RE` before it is used as an argument.
- **Agent output is untrusted data:** strengthened. The shape of the tree a proposer commits can no longer turn file names or link targets into coverage declarations.
- **Fail closed:** both readers keep their existing fail-closed results (`coverage not declared`, None) and add a new, more specific one for a non-regular entry.

## Risks / Trade-offs

- **One more process per read.** `ls-tree` plus `cat-file` replaces `show`. The merge gate runs at most four processes per proposal and `close-candidates` at most eight. No saving is claimed.
- **A proposal committed as an executable file (`100755`) still counts.** Git records the mode, and the text is the same, so it is accepted.
- **Hand-written proposals that are symbolic links stop counting as full.** A human who links `proposal.md` to another file gets every candidate as partial. This is fail-closed, and the guide sentence says so.

## Migration

None. Proposals that are regular files read exactly as before. No state, configuration or result-file field changes.
