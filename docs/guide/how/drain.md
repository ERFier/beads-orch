# Drain
Features: `drain`

## What it does

`orch drain` stops orch from starting new work and lets the work that has started finish. Reviews, answers, rework, merges, archives, change merges and releases go on. It is the opposite of `orch pause --all`, which holds every agent run.

## When it acts

From `orch drain` until `orch undrain`, also across a restart. While the drain is set, orch starts no ticket outside a change that already holds a change slot (an expedite mark does not change that), begins no pipeline run, creates no proposal, plans no change, requests no ranking and applies no bug batch. A pending `orch pipeline start` stays queued, and the `plan` step waits with `waiting: drain`. Tickets of a planned change, a bug batch that holds a slot and mini changes still start, including the replanned ticket that finishes its mini change. `orch unpause` does not end a drain, and a drained orch does not exit.

## What you see

- `orch status` shows `Draining (set by <who> since <time>, <reason>): <n> started units left`, and `Drained since <time>` once nothing started remains. The reason is shown without control characters, cut to 200 characters.
- `orch queue --all` lists a ticket that waits for the drain with the reason `drain`; `orch queue --json` gives the reason code `drain`.
- The log says `drain: started` once, then `drain complete: nothing started remains` once, and `drain: started units again` if a started unit comes back (a reopened ticket).

## What you can decide

- `orch drain [--reason TEXT]` sets the drain; `orch undrain` ends it and new work starts again.
- Both commands are refused inside an agent run. There is no configuration key.
- The commands are in [CLI](../../reference/cli.md).

## Details

[ADR-0138](../../adr/0138-admission-manager.md) (Decisions 7 and 8) and the spec `admission` (`openspec/changes/admission-manager/specs/admission/spec.md`) (REQ-646, REQ-647).
