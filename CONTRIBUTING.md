# Contributing

## Branching

`main` holds releases only; every commit on it is a tagged release `vX.Y.Z` (hatch-vcs derives the version). `develop` holds approved work. Work happens on `feature/`, `fix/`, `docs/` or `chore/` branches off `develop` and is merged with `--no-ff`: by `orch approve`, or by hand after review.

## Workflow

1. Pick or create a ticket in this repo's Beads database. Ticket titles become commit subjects: imperative, capital first letter, no trailing period, at most 72 characters.
2. **Design first** for a new kind, event, configuration key, result-file field or prompt placeholder. Write an ADR in `docs/adr/` (accepted ADRs are immutable; supersede them with a new one).
3. Implement with tests. Behaviour changes need a test in `tests/test_flow.py` or `tests/test_extending.py`, using the fakes.
4. If you change a bundled prompt's first line or a result field, update `tests/fakes/agent` in the same change.
5. Add a changelog fragment for anything a workspace owner notices.
6. Gate: `ruff check . && ruff format --check . && mypy && pytest`. Running the suite needs only Python and the `dev` extra; Go is needed only to change `tests/fakes/bd-go`. To rebuild the fake after editing it: `python tests/fakes/bd-go/build.py`. To force the Python fallback instead of the compiled fake: `ORCH_TEST_FAKE_BD=python pytest`.
   **Reviewer — mandatory step for `tests/fakes/bin/**` changes:** Any change that adds or modifies a file under `tests/fakes/bin/**` (including `SOURCE.sha256`) requires an out-of-band reproducible rebuild. The reviewer MUST run `python tests/fakes/bd-go/build.py` using the toolchain pinned in `tests/fakes/bd-go/go.mod` and confirm that the rebuilt binaries are byte-identical to the committed ones (equivalently, that they match the per-binary hashes in `SOURCE.sha256`). `SOURCE.sha256` records the exact Go version (the `go_version` line) so the reviewer can reproduce the build. This reproducible rebuild is the only control that a committed binary is the genuine output of the committed source. CI also reproducibly rebuilds and byte-compares the committed binaries via the `.github/workflows/fake-bd-integrity.yml` job (runs `python tests/fakes/bd-go/build.py` then `git diff --exit-code -- tests/fakes/bin/` with the pinned Go toolchain) — this automates but does not replace the reviewer's out-of-band rebuild; the reviewer rebuild remains the backstop when CI cannot run.
7. Get a review (code review always; security review for anything that runs subprocesses, touches git state, parses agent output or loads plugins).
8. Merge `--no-ff` into `develop`.

## Commit messages

Imperative subject, at most 72 characters. The body says why. AI-assisted commits end with a `Co-Authored-By:` trailer naming the model.

## Releases

1. On `release/X.Y.Z` off `develop`: `towncrier build --yes --version X.Y.Z --date YYYY-MM-DD`, then commit.
2. Merge `--no-ff` into `main`, tag `vX.Y.Z` (annotated), merge `main` back into `develop`.
3. Push the branches and the tag.
4. Update workspaces with `pipx install --force "beads-orch @ git+ssh://…@vX.Y.Z"`.
5. Tags are never moved.

### Through the change pipeline

In this repo's workspace the change pipeline can do steps 1 and 2 (ADR-0026): its `release` step takes the version from the fragment types, runs the full gate, builds the changelog on an orch-owned release branch, merges it into `main` with `merge_into`, merges the release commit back into `develop` and creates the annotated tag `vX.Y.Z`. It never pushes and never moves an existing tag, so steps 3 to 5 stay yours (the pipeline's `command:install` step may install the tag locally). The manual steps above stay valid, for a workspace without the pipeline or when the step holds. After a manual release, run `orch pipeline skip release`. See [Change pipeline](docs/extending.md#change-pipeline-reposdbpipeline).
