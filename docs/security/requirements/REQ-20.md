# REQ-20: (lifecycle guard — *ticket-lifecycle-guard*)

- Class: security
- Risks: R-9, R-11, R-12, R-33, R-179, R-202
- Blocks release: yes

## Requirement

`run_agent` MUST snapshot the **run's** ticket (status, assignee, orch-owned labels: `role:*` unless
`keep_role_labels`, plus the hold labels from `beads.py`) before the agent starts and restore
differences afterwards using **only** the snapshot values as `bd` arguments, in argument lists, no
`shell=True`: `bd reopen <id>` then `bd update <id> --status <old>` for a closed ticket,
`bd update <id> --assignee=<old>` (one token; empty clears; **never `--force`**),
`label_add`/`label_rm` for labels. No other ticket MAY be touched. `_process_meta` MUST pass
`keep_role_labels=True` for replans. A failing restore call MUST be logged and MUST NOT raise into
the loop. Each restore MUST produce one log line and a `meta["restored"]` history entry. (amended by
ADR-0081) The snapshot MUST also hold the raw `orch` metadata text of the run's ticket (or `""`),
and a difference MUST be restored with `bd update <id> --set-metadata orch=<old>` as one argument,
or `--unset-metadata orch` when there was none; the log line names `orch metadata changed` without
the values.

Offline flow:

Yes

## Security test cases

- (a) a fake agent runs `bd close $TICKET` and `bd update $TICKET --claim`, writes done → the ticket
      ends open with `ready-to-merge`, the assignee is the snapshot's, the log names the restored
      fields, and the fake `bd` call log shows `reopen` then `update --status`;
- (b) a fake agent adds `ready-to-merge` → removed;
- (c) replan flow → the role swap stays;
- (d) a spec-delta run closing **another** ticket → that close stays;
- (e) snapshot assignee `--force` → the fake `bd` receives the single argument `--assignee=--force`
      and no `--force` flag;
- (f) the fake `bd` fails `update --assignee` → logged, the loop continues to the next step;
- (g) (ADR-0081) a fake agent changes, adds and removes the `orch` metadata of `$TICKET`, including
      a value starting with `-` → the snapshot text is written back as the single argument
      `orch=<old>` (or `--unset-metadata orch` when there was none), no agent-written value reaches
      `bd`, and the log says `orch metadata changed` without the values (the guard case in
      `tests/unit/test_agents.py`).
