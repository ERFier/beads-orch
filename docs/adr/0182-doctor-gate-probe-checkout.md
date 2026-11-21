# ADR-0182: `orch doctor --gate` probes in a checkout of the base branch and shows a failed setup's output tail

Status: Accepted · Date: 2026-11-20
Amends: ADR-0023 D5, ADR-0042 D10
Supersedes: none

## Context

ADR-0023 D5 runs the `--gate` probe in an empty temporary directory and drops all output. A
`gate_setup` that installs dependencies (`npm ci`, `poetry install`, `go mod download`) needs the
repo's files, so it failed there although it passed in every real gate, and the line said only
`gate_setup failed (exit 1)`, with no cause and no place to look (field test beads-orch-vmdak,
findings 5 and 14).

## Decision

1. **The probe runs in a temporary detached checkout of the base branch.** The version control port
   provides it with its own fresh path for every probe. Only that checkout is removed afterwards,
   also on error, so overlapping probes of one repo never remove each other's checkout. It is never
   the user's checkout or a ticket worktree, and it holds committed files only. The commands, their
   first program and the quoting stay as in ADR-0023 D5. The empty temporary directory is no longer
   used.
2. **A failed `gate_setup` shows what it printed.** The line gets the last lines of the setup output
   (at most 200 characters, cleaned of control characters) and the directory the setup ran in as its
   hint. Output of a setup that succeeds, and of the probe command, is still dropped. A setup may
   print a secret; the operator who asked for `--gate` sees it only when the setup fails, in the
   operator's own terminal, and the existing risk R-77 covers it.

## Rejected alternatives

- **Keep the empty directory and document that setups must not need files.** The probe stays false
  for the most common setups.
- **The repo checkout.** `gate_setup` could write into the user's checkout.
- **The shared `_change-<branch>` path.** Another detached operation uses it and a concurrent probe
  would delete its checkout.

## Consequences and risks

- A probe needs a git checkout of the base branch (a repo without the branch gets a failing line
  that names it).
- Gate output can now reach the terminal on failure; bounded and cleaned, accepted under R-77.
