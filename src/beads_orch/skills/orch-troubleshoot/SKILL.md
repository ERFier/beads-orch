---
name: orch-troubleshoot
description: Find out why a ticket stopped: logs, needs-human, gate failures, flaky tests, lost runs, stale worktrees.
---

# orch-troubleshoot

Start with `orch status` and `orch queue --all`, then look at the ticket.

## Logs

`orch logs <ticket> --last` prints the ticket's last agent run; `--run <N>` an earlier one. Read the end of the log first.

## Needs-human tickets

orch sets `needs-human` with the cause in the log and the notification. Read the cause, fix it, then remove the label to retry (docs/reference/labels.md). A held merge also needs `orch approve <id>`. If the fix needs a decision about risk, push, tag, publish, product or priority, ask the human.

## Gate failures

`orch gate run --stage attempt <ticket>` replays the gate orch would run and moves nothing; `--stage integration`, `base` and `release` replay the later gates. Run the repo's gate setup first in the same shell. A failure caused by the environment (a missing tool, a shadowed fake) is not a code defect: report it and do not weaken the test.

## Flaky tests

Replay the gate twice. If it passes once and fails once, file the test with `orch backlog --from <ticket> --title <title>` and name the test; do not skip or delete it. `orch metrics --tests` shows the slowest tests.

## Lost runs

If a run died (crash, timeout, provider pause), `orch status` shows it and the next `orch run` replays it. Check `orch doctor` and `orch unpause` if a provider pause is stale.

## Stale worktrees

`git worktree list` shows the worktrees. orch owns the ones it created; do not delete or move them by hand while a run uses them. If one is stale after a crash, report it to the human.
