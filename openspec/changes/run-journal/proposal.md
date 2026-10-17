# Proposal

## Why

orch keeps no structured record of what it ran. Every question about time, cost or progress is answered by reconstructing it from file names, file times and agent transcripts.

- **Agent runs are hard to find.** `.orchestra/logs/<db>__<ticket>__<tool>__<epoch>.log` holds only the final stdout/stderr, written when the run ends. The transcript lives in the tool's own store (Claude: `~/.claude/projects/<cwd-slug>/<session>.jsonl`), and nothing links it to the ticket. On 2026-10-16 the 08l.28 agent's reasoning had to be found by guessing the worktree slug.
- **Gate time is invisible.** orch logs no line when a gate starts and no duration when it ends. Whether the parallel suite (test-tiers, 0.11.0) paid off could on 2026-10-17 only be estimated from agent log times and console lines (merge about 5 min instead of 12–16 min). During a merge gate the console's last line names an agent that has already finished.
- **Cost is invisible to orch.** Tokens and cost per run exist only in the developer script `scripts/orch_stats.py`, which matches transcripts to runs by start time. A workspace that does not develop orch has no cost view at all.
- **Later candidates need the data:** ETA estimates (`beads-orch-esx`) and the UI (`beads-orch-izs`) are blocked on a run journal, and the change pipeline (`beads-orch-m62`) needs statistics from orch itself.

This change takes the candidates `beads-orch-igz` (agent-run-logs), `beads-orch-8m8` (token-metrics) and the remaining part of `beads-orch-b9z` (log the gate start and its duration).

## What Changes

- **Run journal:** orch appends one JSON line per agent run and per gate to `.orchestra/runs.jsonl`:
  - agent run: ticket, db, role, kind, tool, provider, model, attempt, session id, start, end, exit code, failure class, result status, log path, transcript path when the strategy knows it;
  - gate: ticket, stage (attempt, merge, rerun), command, start, end, outcome (passed, failed, timed out, env, reused), flaky.
- **Gate lines on the console:** `<ticket>: attempt gate started` / `merge gate started` before a gate runs, and its duration on the result line (`gate passed in 312 s`, `gate failed in 41 s`, `gate reused`).
- **Usage per run:** strategies may read tokens and cost of a finished run (input, cached input, cache writes, output, cost in USD when the tool reports it) from the tool's own records, parsed as untrusted data with only known fields. Claude Code and Codex get readers; tools without one record nothing. The usage goes into the run's journal line.
- **`orch logs <ticket>`** lists a ticket's runs and gates from the journal; `--last` or `--run N` prints a run's log and its transcript path.
- **`orch metrics`** sums the journal per change/epic, ticket, role, tool and day: runs, agent time, gate time, tokens, cost. `--since <date>` limits the window; `--csv` writes the rows.
- `scripts/orch_stats.py` reads the journal when it exists and falls back to its current reconstruction for older runs.

## Capabilities

### New Capabilities

- `run-journal`: the record orch keeps of every agent run and gate, the gate lines on the console, and `orch logs`.
- `run-metrics`: usage capture per run and the `orch metrics` report.

### Modified Capabilities

None.

## Impact

- **Code:** `agents.run_agent` (journal line, transcript path), `gitops.run_gate` / `_execute_gate` (gate lines and journal), `strategies` (optional usage reader per strategy), `cli.py` (`logs`, `metrics`), a small journal module, `scripts/orch_stats.py`.
- **Data:** new file `.orchestra/runs.jsonl` (append-only, local, never sent anywhere). Transcript paths point into the user's home; their contents are not copied.
- **Config:** none required. An optional `[general] journal = false` turns the journal off.
- **Security:** transcripts and tool records are untrusted input (size limits, known fields only, never executed); the journal holds no prompt text and no secrets.
- **Docs:** `docs/architecture.md`, README (`orch logs`, `orch metrics`), `docs/run-statistics.md` ("How to update"), an ADR.
- **Out of scope:** ETA estimates (`beads-orch-esx`), a graph or UI (`beads-orch-fep`, `beads-orch-izs`), cost limits that stop work.
