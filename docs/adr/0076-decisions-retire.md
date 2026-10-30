# ADR-0076: Humans retire decision records with `orch decisions retire`

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-plld` · Spec `openspec/changes/decisions-retire` · Amends ADR-0074 (Decision 2: the registry gains a human writer and the field `retired`; Decision 8: a fourth command)

## Context

- **Only an architect's result can take a decision out of the prompt.** A registered decision record leaves the prompt selection only when a later architect result names it in `supersedes` (ADR-0074 Decision 6). `orch decisions` has `import`, `list` and `accept`, and no command that takes a record back.
- **The workaround looks like a fault.** Observed 2026-10-30: after `orch decisions import` (Workflow follow-up `beads-orch-qgi5`), the imported records `beads-orch-yt5b` and `beads-orch-tzat` ("Confirmed a third time", "Confirmed a fourth time") only repeated the `gate_setup` decision `beads-orch-ag7s`. The supervisor took them out of the prompt by removing their `decision` label. `bd show` on 2026-10-30 confirms both are closed records of type `decision` without labels, while `beads-orch-ag7s` keeps its label. `decisions.records` lists by that label, so `orch decisions list` shows both as `missing`. That state is meant to flag a fault. The dead registry entries stay, and orch's state holds no reason.
- **No saving is claimed.** The change gives humans a recorded way to do what they already do by hand.
- **Code facts the decisions rely on** (`src/beads_orch/decisions.py`, `cli.py`, `beads.py`, `state.py`; ADR-0074):
  - *Registry.* The state map `decisions` holds, per repo, one entry per registered record: `sha`, `date`, `adr`, `areas`, `change`, `scope`, `superseded_by` and `source`. `decisions.entry_ok` loads an entry field by field and returns only these keys. A bad field drops the entry with a log line (`load_map`). Only `decisions.py` writes the map.
  - *States.* `state_of(db, rid, entry, row)` returns `missing` (no row), `changed` (type not `decision`, or digest mismatch, logged once), `superseded by <id>`, or `ok`. `select` keeps only `ok` entries, so the prompt shows only those. `list_lines` prints `id date adr scope state title`.
  - *Rows.* `records(db)` reads `bd list --all --label decision --limit 0 --json`. A record without the label therefore has no row and reads as `missing`. This is what the 2026-10-30 workaround caused.
  - *Supersession.* `supersede(s, db, new, olds)` skips an old record that is unregistered or already superseded (log line), sets `superseded_by`, and runs `beads.dep_add(db, new, old, "supersedes")`. A failing link is logged. `check` accepts an architect's `supersedes` only for registered, unsuperseded ids of the repo. `drop_change` removes the entries of an abandoned change and resets `superseded_by` on the entries they superseded.
  - *Commands.* `cli.cmd_decisions` handles `list`, `import` and `accept`. It returns exit 2 for an unknown repo and exit 1 for `OSError`, `RuntimeError`, `SubprocessError` and `ValueError`, and saves the state after a write. `decisions.accept` checks every id before it registers any, and prints `decisions accept: <id>: …` to stderr with exit 2. The whole group `decisions` is in `REFUSED_IN_AGENT_RUN`; inside an agent run it exits 2 before any state read or `bd` call.
  - *Helpers.* `beads.comment_add(db, tid, text)` runs `bd comments add <tid> <text>` as an argument list. `state.clean_reason` removes Unicode `C*` characters, strips and cuts to 200 characters; `orch pause --reason` stores its reason this way.
  - *Records stay closed.* Records are closed when they are registered at a merge or imported. Neither the digest nor the state depends on the record's status or comments.

This ADR takes the candidate `beads-orch-plld` (`orch decisions retire`, the human counterpart of `supersedes` and of `orch decisions accept`).

Goals: a human can take a registered record out of the prompt, with or without naming the decision that replaces it; the reason is kept in orch's state and is visible to humans in Beads; `orch decisions list` shows a retired record as `retired`, not as a fault. Non-goals: undoing a retirement, filtering `orch decisions list`, an `orch doctor` check for `missing` entries (backlog findings); any change to the architect's `supersedes` field (REQ-359 is unchanged) or to the prompt selection rules.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-371 and REQ-372 (class `spec`). REQ-365 is MODIFIED and keeps its id.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-365 | orch decisions list and accept show and vouch for records | decision-records | MODIFIED |
| REQ-371 | orch decisions retire takes registered records out of the prompt | decision-records | ADDED |
| REQ-372 | A retirement is recorded with its reason | decision-records | ADDED |

## Decision

### Decision 1: One human command, `orch decisions retire` (REQ-371; amends ADR-0074 Decision 8)

`orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>` is a fourth action of the group `decisions`. `--reason` is required in both forms. The group stays in `REFUSED_IN_AGENT_RUN`, so an agent run gets exit 2 before any state read or `bd` call. `orch-agent` gets no counterpart.

- With `--by <new>`, each record gets `superseded_by = <new>` and a `supersedes` link from `<new>`, as an architect's `supersedes` does (ADR-0074 Decision 6). `supersede` is reused for both.
- Without `--by`, each record is retired (Decision 2).

Rejected:

- **Two commands, `supersede` and `retire`.** They share the arguments, the checks and the reason. One command with an option matches the candidate.
- **Removing the registry entry.** The record would vanish from `orch decisions list`, the reason would be lost, and `orch decisions accept` could register it again without review of why it was dropped.
- **Relabelling or editing the record in Beads.** That is today's workaround. Labels are a mirror for humans and never the rule (ADR-0074 Decision 2). An edit makes the record `changed`.
- **An `orch-agent` command.** Agents would take reviewed rules out of their own prompts.

### Decision 2: The registry entry keeps `retired: {date, reason}` (REQ-372, REQ-365; amends ADR-0074 Decision 2)

Each record handled by the command gets the entry field `retired = {"date": "YYYY-MM-DD", "reason": "<reason>"}`, in both forms. `--by` sets `superseded_by` in addition. Setting `retired` with `--by` too has two effects: the reason is always stored in one place, and when `drop_change` later removes the record named by `--by` and resets `superseded_by`, the retired record stays out of the prompt.

- `entry_ok` accepts a missing or null `retired`, or an object whose `date` is a valid `YYYY-MM-DD` date and whose `reason` is a string of 1 to 200 characters. Other keys of the object are ignored. Any other value drops the entry with the existing log line, as for every other bad field. A dropped entry is unregistered, so it is never in a prompt either. The clean entry always has the key `retired` (null or `{"date", "reason"}`).
- `state_of` checks in this order: `missing`, `changed`, `superseded by <id>`, `retired`, `ok`. `select` already keeps only `ok`, so a retired record never reaches a prompt without a change to `select`.
- `orch decisions list` shows the state `retired` in its existing state column (REQ-365, modified).
- `check` (the architect's `supersedes`) is unchanged. An architect may still name a retired record; the record stays out of the prompt and `orch decisions list` shows `superseded by <id>`.

With this, the registry has a human writer next to orch's merge path: `orch decisions accept` already registers records, and `orch decisions retire` now also sets `superseded_by` and `retired`. Both write only through `decisions.py`.

Rejected:

- **A separate state map of retirements.** Two maps for one record's state can disagree; the entry is the record's rule.
- **The reason only as a Beads comment.** Agents can run `bd` and edit or add comments. The state keeps orch's copy.
- **`retired` only without `--by`.** The reason of a supersession would need another field, and `drop_change` would put the old record back into the prompt.

### Decision 3: Every argument is checked before any write (REQ-371)

`decisions.retire(s, db, ids, by, reason)` validates the whole call first, like `accept`:

- the reason after `state.clean_reason` (Unicode `C*` removed, stripped, cut to 200) is not empty;
- each id passes the id rule, is registered for the repo, has no `superseded_by` and no `retired`, and is not repeated;
- `--by`, when given, passes the id rule, is registered for the repo, has no `superseded_by` and no `retired`, and is not one of the ids.

A failing check prints `decisions retire: <id>: <why>` (or `decisions retire: --reason is empty`) to stderr, with the id cut by `approval.clean`, and returns 2. Nothing is written. A record whose state is `missing` or `changed` may be retired: clearing such dead entries is one purpose of the command. The `--by` record needs no `ok` state, the same rule as for an architect's `supersedes`.

Rejected:

- **Handling each id on its own and skipping bad ones.** A typo would retire part of the selection; `accept` already sets the all-or-nothing precedent.
- **Requiring the `--by` record to be `ok`.** That would be stricter than the architect's path for the same link, and needs a `bd list` before the checks.

### Decision 4: The registry first, then the Beads mirror; no status change (REQ-372)

After the checks, `retire` writes the registry entries: `retired`, plus `superseded_by` and the link through `supersede` with `--by`. Then it adds one comment per record:

- with `--by`: `Superseded by <by> (orch decisions retire): <reason>`;
- without: `Retired (orch decisions retire): <reason>`.

The comment starts with fixed words, so it never starts with `-`. The reason is only the value of one argument-list element. A failing comment or link prints `decisions retire: <id>: <comment|link> not written: <Type>` to stderr and changes nothing else. The registry is the rule; the exit code stays 0. It prints each retired id on stdout, as `accept` does. `cmd_decisions` saves the state after the call, also when a `bd` call raised.

The command never closes, reopens, relabels or edits a record. A closed record stays closed, an open one stays open, and its digest still matches. A record whose `decision` label was removed is not relabelled; the Workflow follow-up re-adds the labels of this repo's two records by hand.

Rejected:

- **Closing an open record.** The candidate keeps the status as it is. An open, accepted record is a human's choice.
- **Exit 1 on a failing comment.** The registry is already written. A rerun would be refused as "already retired". The warning names what is missing so a human can add it.

### Invariants

- **No push, tag or branch move.** The command writes the state and calls `bd`; it runs no git command.
- **Hooks never stop the loop.** Untouched; no hook event is added.
- **Agent output is untrusted data.** The command is refused inside an agent run. The reason is human text, cleaned and cut. It reaches the state and the value of a `bd comments add` argument behind fixed leading words, never an option, a command or a prompt line. Ids are checked against the registry before any `bd` call.

## Implementation guidance

The tasks of `openspec/changes/decisions-retire/tasks.md` (2–4) cut this into tickets; each names its tests.

- `src/beads_orch/decisions.py`:
  - `entry_ok(raw: object) -> dict | None` loads `retired` as in Decision 2.
  - `state_of(...)` returns `retired` after `superseded by <id>` and before `ok`. `select` is unchanged.
  - `retire(s: dict, db: str, ids: list[str], by: str | None, reason: str) -> int` (Decisions 3 and 4). It imports `state.clean_reason` lazily, as `decisions.py` does not import `state` at module level. Error path: stderr line and return 2 before any write; a failing `bd` call after the write is a stderr warning with return 0.
  - `supersede` reports failed links to `retire` (an optional warning callback or the returned failed ids) and keeps its log lines for the merge path.
- `src/beads_orch/cli.py`: the action `retire` in the `decisions` subparsers (`ids` with `nargs="+"`, `--by` with metavar `ID`, `--reason` required). `cmd_decisions` calls `decisions.retire` and saves the state in a `finally` after it, as for `import`.
- Docs: `docs/extending.md` ("Decision records (ADR-0074)": the command row, the state `retired` in the `list` row, the human path in the supersession bullet), `docs/architecture.md` (the `decisions.py` module row, the state-map row, the security-model sentence), `docs/reference/cli.md` (generated), one `added` fragment.
- Tests, offline: `tests/unit/test_decisions.py` (the field, the state, `select`, the refusal inside an agent run) and `tests/integration/test_decisions_cli.py` (`test_req371_retire`, `test_req372_recorded`, the new case of `test_req365_list_accept`) with the fake `bd`. No new e2e test; no test is weakened or removed.

## Consequences

- New: the command `orch decisions retire`; the optional field `retired` in the entries of the state map `decisions`; the state `retired` shown by `orch decisions list`. No `orch.toml` key, result-file field, journal field, hook event, kind, placeholder, label, environment variable or dependency. Not BREAKING: every state and configuration that loads today still loads.
- Amends ADR-0074 Decision 2 (the registry gains a human writer and the field `retired`) and Decision 8 (a fourth command in the group `decisions`).
- **Security.** REQ-371 and REQ-372 (added) and REQ-365 (modified) cover the flow "human `orch decisions retire` → registry entry, Beads comment and link". The security architect adds the threat-model rows and the index lines in a separate ticket. The command is refused inside an agent run; the only new subprocess arguments are `bd comments add` and `bd dep add` argument lists with registry-checked ids and the cleaned reason behind fixed leading words.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | A human retires the wrong record. | All arguments are checked first, and the output names every retired id. There is no undo command in this change (backlog finding). Until one exists, a human removes `retired` (and `superseded_by`) from the entry in `state.json` while orch is stopped. |
  | An agent removes the comment or adds a misleading one. | The registry keeps the reason. Comments are a mirror for humans, like labels and links. |
  | An older orch runs after a rollback. | It does not know `retired`, drops the field when it saves, and shows records retired without `--by` again. Records retired with `--by` stay superseded. |
  | `orch decisions list` grows with retired records. | Filtering is a backlog finding; the state column tells them apart. |

- **Migration:** none at upgrade: a state without `retired` loads as before, and no workspace changes its `orch.toml`. This repo's two records retired by label (`beads-orch-yt5b`, `beads-orch-tzat`) are migrated in the Workflow follow-up: re-add the label `decision`, check that both show `ok`, then run `orch decisions retire --repo beads-orch beads-orch-yt5b beads-orch-tzat --by beads-orch-ag7s --reason "Repeats the gate_setup decision beads-orch-ag7s"`. Rollback reverts the change merge, with the effect named in the risks: records retired without `--by` return to the prompt, records retired with `--by` stay superseded.
