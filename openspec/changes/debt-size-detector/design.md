# Design

## Context

The debt framework (ADR-0166) has one registry in `app/debt.py`, a pure service `services/debt.py` (`Detector`, `Finding`, `candidate_text`, `plan`) and the one filing function `file_findings`. A `pass` detector runs after the merge pass while the journal or the config changed (REQ-714); a `candidate` finding is filed with the frame of REQ-715 under its orch-key (REQ-717) and recorded in `debt.<detector>.<db>.<group>` (REQ-718). Detectors may read the journal, `state.json`, the configuration and git (REQ-713).

ADR-0119 Decision 6 made the layer rules a gate test (`tests/unit/test_import_boundaries.py`): a rule recorded in the repo, checked offline on every change. The user asked for size budgets the same way (2026-11-06), on top of a detector that files work. File sizes measured on 2026-11-12 are in the proposal's Why.

Goals: a budget file the repo owns; one pure check used by the gate test and the detector; the ratchet in orch's own gate; a `size-debt` detector that files one P1 candidate with a target.

Non-goals: function size, other structural detectors, a ratchet in orch's acceptance gate for other repos, splitting files (proposal's Out of scope).

## Decisions

### Decision 1: The budget lives in a TOML file the repo owns

The limits and the per-file entries are repo content, reviewed with the code they bound:

```toml
slack = 50

[[limit]]
include = ["src/*.py"]
lines = 1000

[[limit]]
include = ["tests/*.py"]
lines = 1500

[files."src/beads_orch/app/candidates.py"]
lines = 2572
reason = "recorded at ratchet start (debt-size-detector, 2026-11-12); split planned through size-debt"
```

Patterns are matched with `fnmatch.fnmatchcase` on the repo-relative POSIX path, so `*` also matches `/`; a file belongs to the first matching group and files no group matches are not measured. Lines are physical lines: the count of `\n` plus one when the content does not end with one (`wc -l` plus a last unterminated line). Parsing uses `tomllib` and accepts only these keys, with bounds (at most 50 groups of at most 20 patterns, at most 2000 entries, strings of at most 300 characters, `lines` from 1 to 1,000,000), so a hostile file cannot grow the input.

*Rejected:* limits in `orch.toml`. The workspace file is not reviewed with the change that grows a module, and the gate test of the repo could not read it. *Rejected:* one global limit without groups. Test files are legitimately longer than modules (tests/ has 4 files over 1,500 lines, src/ 14 over 1,000), and one number either floods entries or hides module growth.

### Decision 2: Entries are the ratchet; slack keeps them tight

A file over its group limit needs an entry; the entry is the recorded debt. The check (REQ-728) reports `over`, `stale`, `loose` and `reason`. Growth over an entry fails; raising the entry is a visible diff of `size-budget.toml` with its `reason`, which the reviewer judges (`docs/agents/reviewer.md`). Shrinking by more than `slack` fails until the entry is lowered, so a budget can only follow the file down. `slack` (default 50) keeps small edits of a large file from touching the budget file in every ticket.

*Rejected:* comparing with the base branch's budget in the test. A unit test has no base ref and must not start git (test tiers); the diff is already what the reviewer sees. *Rejected:* slack 0. Every ticket that shortens a large file would edit `size-budget.toml`, and parallel tickets would conflict on it.

### Decision 3: One pure check, two callers

`services/sizebudget.py` (standard library only, ADR-0119 `services`): `parse(text) -> Budget`, `count_lines(data: bytes) -> int`, `check(sizes, budget) -> list[Violation]`, `excess(sizes, budget) -> list[FileExcess]`. `tests/unit/test_size_budget.py` walks the working tree in-process (no git process) and calls `check`; the detector feeds it counts from git. One rule set, so the gate and the detector never disagree on what a limit means.

*Rejected:* a separate `orch size-check` command run as a gate command. It adds a CLI command for one repo's test and needs orch installed in the gate environment; packaging the check for other repos is out of scope.

### Decision 4: The detector reads the base tip from git, nothing else

`app/sizedebt.py` holds the detector `size-debt` (trigger `pass`, output `candidate`, cap 1). It reads, at the repo's base branch tip: the budget file through `adapters/git/ops._tree_file` (one regular blob, ADR-0150), and the line counts of the regular-file blobs (modes `100644`, `100755`) that a group matches, through one new helper `tree_line_counts(cwd, rev, match)`: one `git ls-tree -r -z --full-tree` and one `git cat-file --batch` over the matched blobs, argument lists only. Symlinks and submodules are not counted. The working tree, open branches, ticket text and agent output are never read (REQ-713).

The finding: group `-`, key `size-debt:<db>`, title `Reduce oversized files of <db>`, `measured` the excess, `target` `size_debt_target`, `rank` the excess. The frame of REQ-715:

- `Target: excess lines over the size limits <= <target> (size_debt_target); measured <excess> at <base> <short sha>.`
- Diagnosis: start with the files of largest excess; for each, name the responsibilities it mixes and the layer of `docs/architecture-target.md` (or the repo's equivalent) each belongs to; check for duplicate code paths before splitting; prefer moving whole responsibilities over shaving lines.
- Scope: split modules and test files, move code between modules and layers, and lower or remove entries in the budget file; never raise an entry, a limit or `slack`, and never weaken a test.
- Data (escaped JSON): base sha, the groups, `slack`, the excess, the number of measured files, and at most 20 files, largest excess first, with `path`, `lines`, `limit`, `budget` and `reason` (cut to 200 characters), plus the count of `over` findings at the base tip (non-zero means a ratchet was bypassed).

To keep the cost of a pass bounded, the detector remembers in memory the base tip of its last complete run per repo and returns the stored result while the tip is unchanged; this is behaviour, not a claimed saving (see Risks).

*Rejected:* measuring the dispatcher's checkout of the repo. It may hold uncommitted or other-branch files; the base tip is what was merged. *Rejected:* a `ticket` output. The excess is a repo-wide aggregate that no single fix ticket reaches (user direction 2026-11-03).

### Decision 5: Refile only on growth

The filing function stores `measured` next to `ticket` and `filed` in the `size-debt` entry (a field added to the REQ-718 entry; other detectors do not write it, and a missing `measured` reads as "never filed"). With the candidate open it is reused (REQ-717). After it is closed, a new one is filed only when the excess exceeds the stored `measured`. A change that covers the candidate only partly keeps it open through `close-candidates` (coverage rule), so a partial fix does not need a refile; a candidate closed without a fix is not refiled until the debt grows.

*Rejected:* refiling whenever the excess is over target. A human who closes the candidate would see it again after every merge. *Rejected:* refiling after N merges. It adds a counter and a key for a case that the coverage rule already handles.

### Decision 6: Configuration and feature

Per repo: `size_budget` (repo-relative path, no `..`, not absolute; unset: off) and `size_debt_target` (integer ≥ 0, default 0), declared in `platform/confkeys.py` like `flaky_debt_threshold`. The feature `size-debt` is registered in `app/sizedebt.py` (`keys` `repos.*.size_budget`, `tunes` `repos.*.size_debt_target`, `default_on=False`, `docs` `docs/guide/how/size-debt.md`), and `beads_orch.app.sizedebt` is added to `hooks.BUILTIN_FEATURE_MODULES` (decision of 2026-11-05). `orch doctor` warns when `size_budget` is set while the journal is off (REQ-719: no detector runs) and when the file is absent or fails parsing at the base tip. This repo's `orch.toml` sets the keys only in the Workflow follow-up, after a release that knows them.

*Rejected:* turning the detector on by the presence of `size-budget.toml` alone. An opt-in key keeps orch from filing candidates in a repo that has such a file for another tool.

## Invariants

- **No push, no tag, no branch move.** The detector reads git with `ls-tree` and `cat-file`; filing stays in `app/debt.py`.
- **The loop never stops.** Errors are caught per detector and repo by `run_pass` (REQ-719); a failed run writes no state.
- **Untrusted data.** The budget file is written by agents and merged after review. It is parsed with `tomllib`, only known keys within bounds are used, and every path and reason reaches ticket text only inside the escaped JSON block. Nothing from it becomes a command or an argument other than the fixed git invocations, which take blob ids that `ls-tree` returned.
- **Hooks never stop the loop.** No hook event is added.

## Risks / Trade-offs

- **orch's own excess files a candidate at once.** With `size_debt_target = 0` the first pass after the follow-up files a candidate for about 10,000 lines (6,676 in src, 3,590 in tests). → Intended: it is the debt; the follow-up sets the target deliberately and the candidate goes through ranking.
- **Entries need a reason a reviewer accepts.** The initial entries carry a generic reason. → The candidate's scope removes entries rather than adding new reasons.
- **Cost per pass.** One `ls-tree` and one `cat-file` per repo when the base tip moved. Not measured; the in-memory tip check keeps it to once per base change. → The Workflow follow-up compares pass durations in the journal before and after.
- **Edits outside orch.** A base moved by a human merge is measured at the next pass after the journal changes. → Accepted; merges under orch always write the journal.

## Migration Plan

One change, no state migration: the `size-debt` entry is new and `measured` is a new field. The ADR first, then the service, then the repo budget and gate test, then config and detector, then docs, then the merge gate. The workspace turns the detector on in the Workflow follow-up.

## Open Questions

None.
