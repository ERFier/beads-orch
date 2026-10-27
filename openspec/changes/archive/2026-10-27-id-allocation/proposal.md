# Proposal

## Why

- **Parallel branches take the same sequential ids.** Seen on 2026-10-25 at 23:45, the first live base conflict after ADR-0038:
  - `develop` (question-triage follow-up `beads-orch-aij0`) and `feature/change-ticket-tree` both added the threat-model risks `R-164` and `R-165`;
  - `beads-orch-12f6` picked ADR-0041, which `feature/change-ticket-tree` had already taken;
  - the merge-resolve agent (`beads-orch-jnlm.16`) renumbered the branch's `R-164..R-168` to `R-169..R-173`. That took 27 min from conflict to resolution, and a review approved it.

  Every agent picks "the next free number" from the files of its own branch: the architect prompt says "following the existing numbering", the system architect prompt says "next free number", and this repo's proposals say "the next free ids are REQ-… unless a change merged in between takes them". A branch does not see the ids on other open branches. With `max_parallel > 1` (ADR-0046), two branches that both add an ADR, a `REQ-`, `R-`, DFD or STRIDE row id will pick the same number. The same happens between a change's integration branch and a ticket on the base.
- **The ids are spread over many branches.** On 2026-10-27 this repo has 66 local branches. One `git grep -o -w` for `REQ-` over all of them, limited to `docs/adr`, `docs/security` and `docs/decisions.md`, took 0.4 s wall and found 287 distinct ids, the highest `REQ-287`. The same grep over `openspec/changes` also finds `REQ-999`, an example id in an archived spec, so a scan must be limited to the configured decision and security paths.
- **How many conflicts this avoids is not measured.** The observed case cost one resolution ticket and 27 min. The Workflow follow-up counts id collisions in resolution tickets before and after.

This change takes the candidate `beads-orch-zavs`.

Candidates: beads-orch-zavs

## What Changes

- **A command reserves sequential ids.** `orch-agent ids <prefix> [--count <n>]` inside agent runs, and `orch ids <prefix> [--count <n>] [--repo <db>]` for humans, prints `n` ids (1–20, default 1), one per line. Example: `orch-agent ids REQ- --count 3` prints `REQ-288`, `REQ-289` and `REQ-290`. Every printed id is higher than:
  - every id with that prefix in the repo's `adr_dir`, `security_dir` and `decisions_file` on every local branch (`refs/heads/*`);
  - for the prefix `ADR-`, also the number that starts each file name in `adr_dir`;
  - every id still reserved for the repo.

  The prefix is one to eight capital letters with an optional trailing `-` (`ADR-`, `REQ-`, `R-`, `SREQ-`, `F`, `CP`). Ids keep the zero padding of the highest id found (`ADR-0051`).
- **Reservations are recorded until the base branch passes them.** Each printed id is recorded in a new `state.json` section `ids` with the ticket (or `human`) and the time, in the same hold of the state lock that chooses it, so two concurrent calls never print the same id. A reservation is dropped when the repo's base branch has an id with that prefix at least as high. A reserved id that no change uses leaves a gap. Gaps are allowed: no check needs ids to be consecutive.
- **Prompts reserve before they number.** The bundled `proposer`, `architect`, `security-architect`, `system-architect`, `system-security-architect`, `worker` and `merge-resolver` prompts tell the agent to take every new sequential id from `$ORCH ids` and to keep ids its ticket or change already names. `openspec-input.md` tells the planner to copy the ids a change names into the tickets verbatim, never to choose new ones. First lines are unchanged.
- This repo's `openspec/config.yaml` context says that a change's ADR number and requirement ids are reserved with `orch-agent ids`.

New: the `orch-agent` subcommand `ids`, the `orch` subcommand `ids`, and the `state.json` section `ids`. No new `orch.toml` key, result-file field, journal field, hook event, kind, label, placeholder, module or dependency. Not BREAKING for `orch.toml`, `state.json`, result files or the journal. An older orch keeps the `ids` section as an unknown key.

Out of scope:
- Conflicts where both sides only add lines at the same place (the end of the requirement index, of the risk register or of `decisions.md`). With distinct ids they are keep-both conflicts. A `merge=union` attribute and the threat-model split (`beads-orch-mynt`) are separate candidates.
- Renumbering ids that already collide, and checking that a branch uses only reserved ids.
- Several orch processes on one workspace. Reservations live in the local state; a shared store is state-in-beads (`beads-orch-1t6`).
- Ids that humans or agents write without the command, and ids outside the configured paths (OpenSpec examples, test names).

## Capabilities

### New Capabilities

- `id-allocation`: reserving sequential ids across every local branch, the lifetime of a reservation, the input checks of the command, and the prompt rule to use it.

### Modified Capabilities

- `agent-confinement`: `orch-agent` offers the subcommand `ids` besides `ask`, `backlog` and `result`.

## Impact

- **Code:**
  - `gitops.py`: the scan of all local branches with one `git grep` call for the ids and one for the `adr_dir` file names;
  - `state.py`: the `ids` section in `_DICT_SECTIONS`, and reserving and pruning under `state_lock`;
  - `cli.py`: `cmd_ids` and the `ids` parser with help;
  - `agentcli.py`: `SUBCOMMANDS` and the dispatch of `ids`, with the ticket from `ORCH_TICKET` and the repo from `ORCH_DB`.
- **Prompts:** the seven prompts above and `openspec-input.md`, first lines unchanged. `tests/fakes/` unchanged.
- **Tests:** offline. Unit tests in `tests/unit/test_ids.py` (parsing, next number, padding, pruning) and `tests/unit/test_prompts.py` or the existing prompt test (the rule is in each named prompt). Integration tests in `tests/integration/test_ids.py` cover temporary git repos with several branches, `orch-agent ids` in a fake run environment, two concurrent calls and the outside-a-run error. The existing agent-confinement test of the subcommand list is extended. No e2e test.
- **Docs:**
  - ADR-0051 (next free number) and its line in `docs/decisions.md`;
  - the Requirement index and an "Id-allocation assessment" in `docs/security/threat-model.md`;
  - `docs/extending.md` (the command and the prompt rule), `docs/architecture.md` (the `ids` state section) and `openspec/config.yaml` (this repo's rule);
  - one `added` changelog fragment.
- **Invariants:** no push, no ref moved or created (the command only reads refs), and nothing passes through a shell. Hooks never stopping the loop is not touched. Agent input is limited to a checked prefix and count. Numbers read from branch content are parsed as bounded integers and never become arguments.
