# Dependencies

orch installs and runs with nothing but Python and a few command-line tools. This page lists what each part needs; the version bounds are those of `pyproject.toml`.

## Runtime

The base install of `beads_orch` has no runtime dependencies and uses the standard library only ([ADR-0004](adr/0004-stdlib-only-applies-to-the-runtime-package.md)). One optional extra exists: `keyring`, `keyring>=25,<27`, which resolves secret references from the system keyring. orch runs without it and names the extra when it is missing ([ADR-0035](adr/0035-secrets.md)).

```console
pip install "beads-orch[keyring]"
```

## Required tools

`orch doctor` checks these ([ADR-0023](adr/0023-orch-doctor-and-check-registry.md)):

- Python, `>=3.11`.
- `git`.
- `bd`, the Beads command, which every database read and write goes through ([how orch uses Beads](beads.md)).
- At least one agent command line, for example `claude` or `codex`. The tools you configure in `orch.toml` decide which; `orch doctor` checks each one's program, version and login.

## Optional tools

- `openspec`, for repos that plan changes with OpenSpec (`openspec_archive` and `openspec_validate`). See [Specs and changes](specs.md).
- `specify`, for repos that use Spec Kit feature folders.
- `towncrier`, for the `release` step of the change pipeline.
- `ntfy`, a server you can send notifications to. orch calls its HTTP address and needs no program.

## Development tools

The `dev` extra holds the tools of the gate: `distlib>=0.3.8,<1`, `pytest>=8,<10`, `pytest-xdist>=3.5,<4`, `ruff>=0.6,<1`, `towncrier>=24,<26` and `mypy>=2.4,<3`. See [Development](development.md).

```console
pip install -e ".[dev]"
```

## Documentation tools

The `docs` extra builds this site: `sphinx>=8.1,<10`, `myst-parser>=4,<6`, `furo>=2024.8.6,<2027` and `sphinxcontrib-mermaid>=1,<3` (draws the Mermaid diagrams, see ADR-0058).

```console
pip install -e ".[docs]"
```

## The Go fake

The fake `bd` that tests use has a Go source with its own manifest, `tests/fakes/bd-go/go.mod` (`go 1.27`). Go is needed only to rebuild the committed fake; installing or running orch never needs it ([ADR-0005](adr/0005-ci-rebuild-and-compare-of-fake-bd-binaries.md)).
