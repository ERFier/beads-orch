# Design

## Context

The decisions rely on these code facts (`src/beads_orch/decisions.py`, `cli.py`, `beads.py`; ADR-0074):

- **Registry.** The state map `decisions` holds, per repo, one entry per registered record: `sha`, `date`, `adr`, `areas`, `change`, `scope`, `superseded_by` and `source`. `decisions.entry_ok` loads an entry field by field and returns only these keys. A bad field drops the entry with a log line (`load_map`). Only `decisions.py` writes the map.
- **States.** `state_of(db, rid, entry, row)` returns `missing` (no row), `changed` (type not `decision`, or digest mismatch, logged once), `superseded by <id>`, or `ok`. `select` keeps only `ok` entries, so the prompt shows only those. `list_lines` prints `id date adr scope state title`.
- **Rows.** `records(db)` reads `bd list --all --label decision --limit 0 --json`. A record without the label therefore has no row and reads as `missing`. This is what the 2026-10-30 workaround caused.
- **Supersession.** `supersede(s, db, new, olds)` skips an old record that is unregistered or already superseded (log line), sets `superseded_by`, and runs `beads.dep_add(db, new, old, "supersedes")`. A failing link is logged. `check` accepts an architect's `supersedes` only for registered, unsuperseded ids of the repo. `drop_change` removes the entries of an abandoned change and resets `superseded_by` on the entries they superseded.
- **Commands.** `cli.cmd_decisions` handles `list`, `import` and `accept`. It returns exit 2 for an unknown repo and exit 1 for `OSError`, `RuntimeError`, `SubprocessError` and `ValueError`. It saves the state after a write. `decisions.accept` checks every id before it registers any, and prints `decisions accept: <id>: …` to stderr with exit 2. The whole group `decisions` is in `REFUSED_IN_AGENT_RUN`. Inside an agent run it exits 2 before any state read or `bd` call.
- **Helpers.** `beads.comment_add(db, tid, text)` runs `bd comments add <tid> <text>` as an argument list. `state.clean_reason` removes Unicode `C*` characters, strips and cuts to 200 characters. `orch pause --reason` stores its reason this way.
- **Records stay closed.** Records are closed when they are registered at a merge or imported. Neither the digest nor the state depends on the record's status or comments.

Goals:
- A human can take a registered record out of the prompt, with or without naming the decision that replaces it.
- The reason is kept in orch's state and is visible to humans in Beads.
- `orch decisions list` shows a retired record as `retired`, not as a fault.

Non-goals:
- Undoing a retirement, filtering `orch decisions list`, a doctor check for `missing` entries (backlog findings).
- Any change to the architect's `supersedes` field or to the prompt selection rules.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements have the reserved ids REQ-371 and REQ-372 (class `spec`, from `orch-agent ids REQ-`). REQ-365 is MODIFIED and keeps its id. The ADR number ADR-0076 is reserved.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-365 | orch decisions list and accept show and vouch for records | decision-records | MODIFIED |
| REQ-371 | orch decisions retire takes registered records out of the prompt | decision-records | ADDED |
| REQ-372 | A retirement is recorded with its reason | decision-records | ADDED |

## Decisions

### Decision 1: One human command, `orch decisions retire`

`orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>` is a fourth action of the group `decisions`. `--reason` is required in both forms. The group stays in `REFUSED_IN_AGENT_RUN`, so an agent run gets exit 2 before any state read or `bd` call. `orch-agent` gets no counterpart.

- With `--by <new>`, each record gets `superseded_by = <new>` and a `supersedes` link from `<new>`, as an architect's `supersedes` does (ADR-0074 Decision 6). `supersede` is reused for both.
- Without `--by`, each record is retired (Decision 2).

*Rejected:*
- **Two commands, `supersede` and `retire`.** They share the arguments, the checks and the reason. One command with an option matches the candidate.
- **Removing the registry entry.** The record would vanish from `orch decisions list`, the reason would be lost, and `orch decisions accept` could register it again without review of why it was dropped.
- **Relabelling or editing the record in Beads.** That is today's workaround. Labels are a mirror for humans and never the rule (ADR-0074 Decision 2). An edit makes the record `changed`.
- **An `orch-agent` command.** Agents would take reviewed rules out of their own prompts.

### Decision 2: The registry entry keeps `retired: {date, reason}`

Each record handled by the command gets the entry field `retired = {"date": "YYYY-MM-DD", "reason": "<reason>"}`, in both forms. `--by` sets `superseded_by` in addition. Setting `retired` with `--by` too has two effects. The reason is always stored in one place. And when `drop_change` later removes the record named by `--by` and resets `superseded_by`, the retired record stays out of the prompt.

- `entry_ok` accepts a missing or null `retired`, or an object whose `date` is a valid `YYYY-MM-DD` date and whose `reason` is a string of 1 to 200 characters. Other keys of the object are ignored. Any other value drops the entry with the existing log line, as for every other bad field. A dropped entry is unregistered, so it is never in a prompt either.
- `state_of` checks in this order: `missing`, `changed`, `superseded by <id>`, `retired`, `ok`. `select` already keeps only `ok`, so a retired record never reaches a prompt without a change to `select`.
- `check` (the architect's `supersedes`) is unchanged. An architect may still name a retired record. The record stays out of the prompt and `orch decisions list` shows `superseded by <id>`.

*Rejected:*
- **A separate state map of retirements.** Two maps for one record's state can disagree; the entry is the record's rule.
- **The reason only as a Beads comment.** Agents can run `bd` and edit or add comments. The state keeps orch's copy.
- **`retired` only without `--by`.** The reason of a supersession would need another field, and `drop_change` would put the old record back into the prompt.

### Decision 3: Every argument is checked before any write

`decisions.retire(s, db, ids, by, reason)` validates the whole call first, like `accept`:

- the reason after `state.clean_reason` (Unicode `C*` removed, stripped, cut to 200) is not empty;
- each id passes the id rule, is registered for the repo, has no `superseded_by` and no `retired`, and is not repeated;
- `--by`, when given, passes the id rule, is registered for the repo, has no `superseded_by` and no `retired`, and is not one of the ids.

A failing check prints `decisions retire: <id>: <why>` (or `decisions retire: --reason is empty`) to stderr, with the id cut by `approval.clean`, and returns 2. Nothing is written. A record whose state is `missing` or `changed` may be retired: clearing such dead entries is one purpose of the command. The `--by` record needs no `ok` state, the same rule as for an architect's `supersedes`.

*Rejected:*
- **Handling each id on its own and skipping bad ones.** A typo would retire part of the selection; `accept` already sets the all-or-nothing precedent.
- **Requiring the `--by` record to be `ok`.** That would be stricter than the architect's path for the same link, and needs a `bd list` before the checks.

### Decision 4: The registry first, then the Beads mirror; no status change

After the checks, `retire` writes the registry entries: `retired`, plus `superseded_by` and the link through `supersede` with `--by`. Then it adds one comment per record:

- with `--by`: `Superseded by <by> (orch decisions retire): <reason>`;
- without: `Retired (orch decisions retire): <reason>`.

The comment starts with fixed words, so it never starts with `-`. The reason is only the value of one argument-list element. A failing comment or link prints `decisions retire: <id>: <comment|link> not written: <Type>` to stderr and changes nothing else. The registry is the rule; the exit code stays 0. It prints each retired id on stdout, as `accept` does. `cmd_decisions` saves the state after the call, also when a `bd` call raised.

The command never closes, reopens, relabels or edits a record. A closed record stays closed, an open one stays open, and its digest still matches. A record whose `decision` label was removed is not relabelled. The Workflow follow-up re-adds the labels of this repo's two records by hand.

*Rejected:*
- **Closing an open record.** The candidate keeps the status as it is. An open, accepted record is a human's choice.
- **Exit 1 on a failing comment.** The registry is already written. A rerun would be refused as "already retired". The warning names what is missing so a human can add it.

### Invariants

- **No push, tag or branch move.** The command writes the state and calls `bd`; it runs no git command.
- **Hooks never stop the loop.** Untouched; no hook event is added.
- **Agent output is untrusted data.** The command is refused inside an agent run. The reason is human text, cleaned and cut. It reaches the state and the value of a `bd comments add` argument, never an option, a command or a prompt line. Ids are checked against the registry before any `bd` call.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| A human retires the wrong record. | All arguments are checked first, and the output names every retired id. There is no undo command in this change (backlog finding). Until one exists, a human removes `retired` (and `superseded_by`) from the entry in `state.json` while orch is stopped. |
| An agent removes the comment or adds a misleading one. | The registry keeps the reason. Comments are a mirror for humans, like labels and links. |
| An older orch runs after a rollback. | It does not know `retired`, drops the field when it saves, and shows records retired without `--by` again. Records retired with `--by` stay superseded. |
| `orch decisions list` grows with retired records. | Filtering is a backlog finding; the state column tells them apart. |

## Migration

None at upgrade: a state without `retired` loads as before. This repo's two records retired by label are migrated in the Workflow follow-up. Re-add the label `decision`, check that both show `ok`, then retire them with `--by beads-orch-ag7s`. Rollback reverts the change merge, with the effect named in the risks.
