# Security requirements
Features: `security-requirements`

## What it does

Each security requirement `REQ-<n>` is one file below `<security_dir>/requirements/`, next to a generated register `README.md` with one line per id. `orch reqs` reads, checks and splits these files, so a requirement can be found and changed without opening one large table.

## When it acts

Only when you run `orch reqs`. It reads files, writes only below the repo's security directory, never commits and makes no `bd` call. `orch reqs` ignores symlinked requirement files and refuses to write through a symlink inside the security directory. A repo is in the folder layout when `requirements/README.md` exists; otherwise it keeps the single file `security-requirements.md`, which `show` and `list` still read.

## What you see

- `orch reqs show REQ-49` prints the file, or the register line of a moved id; an unknown id exits 1.
- `orch reqs list --class security --grep TEXT` prints register lines (case-insensitive).
- `orch reqs index --write` regenerates the register; `--check` exits 1 and prints each problem of the register and of the files.
- `orch reqs split` turns the single file into the folder, or exits 1 and writes nothing when a word check fails or the folder exists (`--force` overwrites).
- Control characters other than newline and tab are removed from output.

## What you can decide

- `--repo` (default: the only repo) or `--dir <security dir>` for a directory outside a workspace.
- There is no configuration key. Command `reqs`: [CLI](../../reference/cli.md).

## Details

The ADR is [ADR-0177](../../adr/0177-security-docs-split.md); the spec `security-requirements` in `openspec/changes/security-docs-split/`.
