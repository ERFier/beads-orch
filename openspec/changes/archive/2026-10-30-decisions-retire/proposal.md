# Proposal

## Why

- **Only an architect's result can take a decision out of the prompt.** A registered decision record leaves the prompt selection only when a later architect result names it in `supersedes` (ADR-0074 Decision 6). `orch decisions` has `import`, `list` and `accept`, and no command that takes a record back.
- **The workaround looks like a fault.** Observed 2026-10-30: after `orch decisions import` (Workflow follow-up `beads-orch-qgi5`), the imported records `beads-orch-yt5b` and `beads-orch-tzat` ("Confirmed a third time", "Confirmed a fourth time") only repeated the `gate_setup` decision `beads-orch-ag7s`. The supervisor took them out of the prompt by removing their `decision` label. `bd show` on 2026-10-30 confirms both are closed records of type `decision` without labels, while `beads-orch-ag7s` keeps its label. `decisions.records` lists by that label, so `orch decisions list` shows both as `missing`. That state is meant to flag a fault. The dead registry entries stay, and orch's state holds no reason.
- **No saving is claimed.** The change gives humans a recorded way to do what they already do by hand.

This change takes the candidate `beads-orch-plld` (`orch decisions retire`, the human counterpart of `supersedes` and of `orch decisions accept`).

Candidates: beads-orch-plld

## What Changes

- **New command `orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>`.** It belongs to the existing human command group `decisions`, which `orch` already refuses inside an agent run. `orch-agent` gets no counterpart.
  - With `--by`: the records are marked `superseded_by <id>` and linked with a `supersedes` dependency, as for an architect's `supersedes`.
  - Without `--by`: the records are marked retired.
  - In both forms the reason is kept in the registry entry and added as a Beads comment to each record. The reason is cleaned and cut like other human reasons.
  - Every id and the `--by` id are checked before anything is written. An id that is not registered, already superseded or retired, or repeated, a bad `--by` id, or an empty reason exits 2 and names it.
  - The command never closes, reopens, relabels or edits a record, so a closed record stays closed and its digest still matches.
- **Registry field `retired`.** A registry entry may carry `retired: {"date", "reason"}`. It is loaded field by field like the other fields. A missing field reads as null.
- **New state `retired`.** `orch decisions list` shows the state `retired`. A retired decision is never shown in a prompt.
- **Docs:** a new ADR (ADR-0076) amending ADR-0074, `docs/extending.md` ("Decision records"), `docs/architecture.md`, the generated CLI reference, the security docs and one `added` fragment.

New CLI command: `orch decisions retire`. New optional field `retired` in the entries of the state map `decisions`. New state shown by `orch decisions list`: `retired`. No new `orch.toml` key, result-file field, journal field, hook event, kind, placeholder, label, environment variable or dependency. Not BREAKING: every state and configuration that loads today still loads.

Out of scope (the candidate lists them as optional; recorded as backlog findings):
- A way back from a retirement (`orch decisions accept` on a retired record, or `--undo`).
- `orch decisions list` hiding retired and superseded records unless `--all`.
- An `orch doctor` check for registry entries whose record is `missing`.
- Changing which records an architect's `supersedes` may name (REQ-359 is unchanged).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `decision-records`: the command `orch decisions retire` and how a retirement is recorded (REQ-371 and REQ-372, added); `orch decisions list` shows the state `retired` (REQ-365, modified).

## Impact

- **Code:**
  - `decisions.py`: `entry_ok` loads `retired`; `state_of` returns `retired`; the new function `retire`.
  - `cli.py`: the action `retire` in the command group `decisions`.
- **Tests:** offline. `tests/unit/test_decisions.py` covers the registry field, the new state and the refusal inside an agent run. `tests/integration/test_decisions_cli.py` covers the command with the fake `bd`. No test is weakened or removed.
- **Docs:** the new ADR-0076, the status line of ADR-0074, `docs/extending.md`, `docs/architecture.md`, `docs/reference/cli.md` (generated), `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `changelog.d/+decisions-retire.added.md`.
- **Invariants:** no push, tag or branch move. Hooks are untouched. The reason is human text. It reaches only the state and the value of a `bd comments add` argument behind fixed leading words, and it never becomes a command, an option or a prompt line.
