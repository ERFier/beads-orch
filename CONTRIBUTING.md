# Contributing

## Branching

`main` holds releases only; every commit on it is a tagged release `vX.Y.Z` (hatch-vcs derives the version). `develop` holds approved work. Work happens on `feature/`, `fix/`, `docs/` or `chore/` branches off `develop` and is merged with `--no-ff`: by `orch approve`, or by hand after review.

## Workflow

1. Pick or create a ticket in this repo's Beads database. Ticket titles become commit subjects: imperative, capital first letter, no trailing period, at most 72 characters.
2. **Design first** for a new kind, event, configuration key, result-file field or prompt placeholder. Write an ADR in `docs/adr/` (accepted ADRs are immutable; supersede them with a new one).
3. Implement with tests. Behaviour changes need a test in `tests/test_flow.py` or `tests/test_extending.py`, using the fakes.
4. If you change a bundled prompt's first line or a result field, update `tests/fakes/agent` in the same change.
5. Add a changelog fragment for anything a workspace owner notices.
6. Gate: `ruff check . && ruff format --check . && pytest`. Running the suite needs only Python and the `dev` extra; Go is needed only to change `tests/fakes/bd-go`. To rebuild the fake after editing it: `python tests/fakes/bd-go/build.py`. To force the Python fallback instead of the compiled fake: `ORCH_TEST_FAKE_BD=python pytest`.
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
