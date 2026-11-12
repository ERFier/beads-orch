# ADR-0169: Size debt: a size budget the repo owns, a ratchet in the gate and a `size-debt` detector

Status: Accepted · Date: 2026-11-12 · Candidate `beads-orch-tofk` (coverage: partial) · Ticket `beads-orch-0bpdv.3` · Spec `openspec/changes/debt-size-detector` · Capability `size-debt` (ADDED REQ-727 to REQ-732); `debt-framework` (MODIFIED REQ-712) · Builds on [ADR-0166](0166-debt-framework.md) (debt framework; adds a fourth detector), [ADR-0119](0119-target-architecture.md) Decision 6 (a rule recorded in the repo and checked in the gate), [ADR-0150](0150-coverage-blob-read.md) (reading one blob at a revision) and [ADR-0095](0095-mechanism-guide.md) (feature registration and guide page)

## Context

**Large modules grew unnoticed.** On 2026-11-01 `cli.py` had 4,158 lines and `gitops.py` 3,615 (candidate `beads-orch-tofk`). No role and no check flagged them. The debt was found only in the analysis that led to [ADR-0119](0119-target-architecture.md), and dissolving it took the `legacy-dissolution` change ([ADR-0168](0168-legacy-dissolution.md)).

**The debt is still there.** Measured on 2026-11-12 at `develop` 37f3797c with `wc -l` over the tracked Python files:

- `src/`: 156 files, 62,327 lines. 14 files are over 1,000 lines, with 6,676 lines over that limit (22 files over 800 lines, 10,174 lines over). The largest are `app/candidates.py` 2,572, `app/gitops.py` 2,168, `app/doctor.py` 2,086, `platform/config.py` 1,736 and `app/pipeline/run.py` 1,727.
- `tests/`: 635 files, 176,734 lines. 4 files are over 1,500 lines, with 3,590 lines over that limit; the largest is `tests/e2e/test_flow.py` with 4,673.

**The debt framework has no structural detector.** [ADR-0166](0166-debt-framework.md) registered `gate-debt`, `test-debt` and `flaky-debt` and left new detectors to their own parts, each at most M.

**The user asked for a ratchet (2026-11-06).** Per-module and per-file size budgets recorded in the repo that may only shrink. A change that grows a file over its budget fails the gate unless it raises the budget with a reason the reviewer sees. This is the pattern of `tests/unit/test_import_boundaries.py` ([ADR-0119](0119-target-architecture.md) Decision 6).

**Findings must be candidates with a target (user direction 2026-11-03).** Small fix tickets did not reach an aggregate target: four gate-time tickets trimmed about 30 s while the gate grew from 384 s to about 850 s. A size finding is aggregate too, so it is filed as a P1 candidate with an explicit target and a scope that can reach it (REQ-715).

**No saving is claimed.** This change records and bounds file size and files work to reduce it. It does not itself shrink a file, and the cost of a detector run is not measured (Risks).

**Candidate and coverage.** This change covers `beads-orch-tofk` in part. Its remaining part (the proposal's `Coverage:` line): function-size budgets (an oversized function inside a file under its budget), and a ratchet for repos orch drives that do not run a size test of their own.

Goals: a budget file the repo owns; one pure check used by the gate test and the detector; the ratchet in orch's own gate; a `size-debt` detector that files one P1 candidate with a target.

Non-goals: function and method size; near-duplicate bodies, duplicate code paths and boundary violations (other detector parts); a size ratchet in orch's acceptance gate for repos without their own size test; packaging the check for other projects; splitting any oversized file (the candidate goes through ranking and planning); a scheduled trigger.

### Requirement changes

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): `openspec/changes/debt-size-detector`. New capability `size-debt`:

- **REQ-727** The size budget file.
- **REQ-728** The size ratchet check.
- **REQ-729** orch's own gate holds the size ratchet.
- **REQ-730** Size debt is configured per repo.
- **REQ-731** The size-debt detector files a candidate with a target.
- **REQ-732** Size debt is refiled only when it grows, and never stops the loop.

MODIFIED, `debt-framework`: **REQ-712** (One registry of debt detectors files every debt ticket) registers `size-debt` as a fourth detector (trigger `pass`) and adds its label to the AST check of the one filing path.

**New contract items:**

- `orch.toml` keys, per repo: `size_budget` (repo-relative path; unset: off) and `size_debt_target` (integer ≥ 0, default 0);
- repo file: `size-budget.toml` in this repo, read by the gate test and, once the Workflow follow-up sets `size_budget`, by the detector;
- state: the field `measured` in the `debt["size-debt"][<db>]["-"]` entry (the section of REQ-718);
- label and detector `size-debt`; feature `size-debt` (guide page `docs/guide/how/size-debt.md`);
- modules: `services/sizebudget.py`, `app/sizedebt.py`; the helper `tree_line_counts` in `adapters/git/ops.py`.

No CLI command, result-file field, hook event, prompt placeholder or dependency is added.

## Decision

### Decision 1: The budget lives in a TOML file the repo owns

The limits and the per-file entries are repo content, reviewed with the code they bound (REQ-727):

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
reason = "recorded at ratchet start (debt-size-detector); reduce through the size-debt candidate"
```

Patterns are matched with `fnmatch.fnmatchcase` on the repo-relative POSIX path, so `*` also matches `/`. A file belongs to the first matching group; files no group matches are not measured. Lines are physical lines: the count of `\n`, plus one when the content does not end with one. Parsing uses `tomllib` and accepts only these keys, with bounds: at most 50 groups of at most 20 patterns, at most 2,000 entries, strings of at most 300 characters, `lines` from 1 to 1,000,000, `slack` from 0 to 10,000 (default 50). An unknown key or a wrong value fails parsing naming the key (`files."src/a.py".owner`), so a hostile file cannot grow the input.

Rejected:

- **Limits in `orch.toml`.** The workspace file is not reviewed with the change that grows a module, and the repo's gate test could not read it.
- **One global limit without groups.** Test files are legitimately longer than modules (`tests/` has 4 files over 1,500 lines, `src/` 14 over 1,000); one number either floods entries or hides module growth.

### Decision 2: Entries are the ratchet; slack keeps them tight

A file over its group limit needs an entry; the entry is the recorded debt. The check (REQ-728) reports:

- `over`: a file above its entry's `lines`, or without an entry above its group limit;
- `stale`: an entry whose file is not measured or not above its group limit;
- `loose`: an entry more than `slack` lines above its file;
- `reason`: an entry without a reason.

Each finding names the file, its lines, the budget and the fix. Growth over an entry fails; raising the entry is a visible diff of the budget file with its `reason`, which the reviewer judges (`docs/agents/reviewer.md`). Shrinking by more than `slack` fails until the entry is lowered, so a budget can only follow the file down. `slack` keeps small edits of a large file from touching the budget file in every ticket. The excess is the sum over measured files of their lines above the group limit, whatever the entries say.

Rejected:

- **Comparing with the base branch's budget in the test.** A unit test has no base ref and must not start git (test tiers); the diff is already what the reviewer sees.
- **Slack 0.** Every ticket that shortens a large file would edit `size-budget.toml`, and parallel tickets would conflict on it.

### Decision 3: One pure check, two callers

`services/sizebudget.py` (standard library and `core` only, ADR-0119 `services` layer) holds the one rule set. `tests/unit/test_size_budget.py` walks the working tree in-process (no git process) and calls `check` (REQ-729); the detector feeds it counts from git (REQ-731). The gate and the detector never disagree on what a limit means.

Rejected:

- **An `orch size-check` command run as a gate command.** It adds a CLI command for one repo's test and needs orch installed in the gate environment; packaging the check for other repos is out of scope.

### Decision 4: The detector reads the base tip from git, nothing else

`app/sizedebt.py` holds the detector `size-debt` (trigger `pass`, output `candidate`, cap 1). At the repo's base branch tip it reads:

- the budget file through `adapters/git/ops._tree_file` (one regular blob, [ADR-0150](0150-coverage-blob-read.md));
- the line counts of the regular-file blobs (modes `100644`, `100755`) that a group matches, through `tree_line_counts` (Implementation guidance, layer note): one `git ls-tree -r -z --full-tree` and one `git cat-file --batch` over the matched blobs, argument lists only.

Symlinks and submodules are not counted. The working tree, open branches, ticket text and agent output are never read (REQ-713, REQ-731).

The finding: group `-`, key `size-debt:<db>`, title `Reduce oversized files of <db>`, `measured` the excess, `target` `size_debt_target`, `rank` the excess. It is filed only when the excess exceeds `size_debt_target`. The frame of REQ-715 ([ADR-0166](0166-debt-framework.md) Decision 4):

- `Target: excess lines over the size limits <= <target> (size_debt_target); measured <excess> at <base> <short sha>.`
- Diagnosis: start with the files of largest excess; for each, name the responsibilities it mixes and the layer of `docs/architecture-target.md` (or the repo's equivalent) each belongs to; check for duplicate code paths before splitting; prefer moving whole responsibilities over shaving lines.
- Scope: split modules and test files, move code between modules and layers, and lower or remove entries in the budget file; never raise an entry, a limit or `slack`, and never weaken a test.
- Data (escaped JSON): base sha, the groups, `slack`, the excess, the number of measured files, at most 20 files (largest excess first) with `path`, `lines`, `limit`, `budget` and `reason` (cut to 200 characters), and the count of `over` findings at the base tip (non-zero means a ratchet was bypassed).

To bound the cost of a pass, the detector keeps in memory the base tip of its last complete run per repo and returns the stored result while the tip is unchanged. This is behaviour, not a claimed saving.

Rejected:

- **Measuring the dispatcher's checkout of the repo.** It may hold uncommitted or other-branch files; the base tip is what was merged.
- **A `ticket` output.** The excess is a repo-wide aggregate that no single fix ticket reaches (user direction 2026-11-03).

### Decision 5: Refile only on growth

The filing function stores `measured` next to `ticket` and `filed` in the `size-debt` entry (a field added to the REQ-718 entry; other detectors do not write it, and a missing `measured` reads as "never filed"). With the candidate open it is reused (REQ-717). After it is closed, a new one is filed only when the excess exceeds the stored `measured` (REQ-732). A change that covers the candidate only partly keeps it open through `close-candidates` (coverage rule), so a partial fix needs no refile; a candidate closed without a fix is not refiled until the debt grows. Where this rule lives: Implementation guidance, refile placement.

Rejected:

- **Refiling whenever the excess is over target.** A human who closes the candidate would see it again after every merge.
- **Refiling after N merges.** It adds a counter and a key for a case the coverage rule already handles.

### Decision 6: Configuration and feature

Per repo: `size_budget` (repo-relative path, no `..`, not absolute; unset: off) and `size_debt_target` (integer ≥ 0, default 0), declared in `platform/confkeys.py` like `flaky_debt_threshold`. A wrong value fails config load naming the repo and the key (REQ-730). The feature `size-debt` is registered in `app/sizedebt.py` (`keys` `repos.*.size_budget`, `tunes` `repos.*.size_debt_target`, `default_on=False`, `docs` `docs/guide/how/size-debt.md`), and `beads_orch.app.sizedebt` is added to `hooks.BUILTIN_FEATURE_MODULES` (decision of 2026-11-05, [ADR-0095](0095-mechanism-guide.md) Decision 5). `orch doctor` warns when `size_budget` is set while the journal is off (REQ-719: no detector runs), and when the file is absent or fails parsing at the base tip. This repo's `orch.toml` sets the keys only in the Workflow follow-up, after a release that knows them.

Rejected:

- **Turning the detector on by the presence of `size-budget.toml` alone.** An opt-in key keeps orch from filing candidates in a repo that has such a file for another tool.

## Invariants

- **No push, no tag, no branch move.** The detector reads git with `ls-tree` and `cat-file` only; filing stays in `app/debt.py` (REQ-712).
- **The loop never stops.** Errors are caught per detector and repo by `run_pass` (REQ-719). A missing or malformed budget file or a git error is logged as `<db>: size-debt check failed: …`, files nothing and writes no state (REQ-732).
- **Untrusted data.** The budget file is written by agents and merged after review. It is parsed with `tomllib`; only known keys within bounds are used, and every path and reason reaches ticket text only inside the escaped JSON block (`json.dumps(..., ensure_ascii=True)`), so no description line starts with `TEST:` (REQ-731). Nothing from it becomes a command or an argument other than the fixed git invocations, which take blob ids that `ls-tree` returned.
- **Hooks never stop the loop.** No hook event is added.

## Consequences and risks

- A file in this repo can no longer grow past its recorded budget without a visible, reasoned diff of `size-budget.toml`.
- Size debt reaches ranking, proposal and planning as one P1 candidate with a target, a diagnosis and a scope.
- **Risk: orch's own excess files a candidate at once.** With `size_debt_target = 0` the first pass after the follow-up files a candidate for about 10,000 lines (6,676 in `src/`, 3,590 in `tests/`). Intended: it is the debt; the follow-up sets the target deliberately and the candidate goes through ranking.
- **Risk: entries need a reason a reviewer accepts.** The initial entries carry a generic reason. The candidate's scope removes entries rather than adding new reasons.
- **Risk: cost per pass.** One `ls-tree` and one `cat-file` per repo when the base tip moved. Not measured; the in-memory tip check keeps it to once per base change. The Workflow follow-up compares pass durations in the journal before and after.
- **Risk (accepted): edits outside orch.** A base moved by a human merge is measured at the next pass after the journal changes; merges under orch always write the journal.
- **Security:** no new trust boundary. The budget file is a new piece of agent-written repo content read by orch; it is bounded, parsed into known keys and reaches ticket text only as escaped JSON, the same path as ADR-0166's data blocks. The git reads take fixed argument lists and blob ids from `ls-tree`. The requirement index lines for REQ-727 to REQ-732 belong to the security architect's index (`docs/security/security-requirements.md`).

## Implementation guidance

Order (tasks.md of the change): this ADR; the pure service; the repo budget and gate test; the tree helper; config keys and the detector; doctor; docs; the merge gate.

**`src/beads_orch/services/sizebudget.py`** (new, standard library and `core` only):

```python
@dataclass(frozen=True)
class Group:
    include: tuple[str, ...]
    lines: int


@dataclass(frozen=True)
class Entry:
    lines: int
    reason: str


@dataclass(frozen=True)
class Budget:
    groups: tuple[Group, ...]
    files: Mapping[str, Entry]
    slack: int = 50


@dataclass(frozen=True)
class Violation:
    kind: Literal["over", "stale", "loose", "reason"]
    path: str
    lines: int | None
    budget: int | None
    message: str  # names the file, its lines, the budget and the fix


@dataclass(frozen=True)
class FileExcess:
    path: str
    lines: int
    limit: int
    budget: int | None
    reason: str | None


def parse(text: str) -> Budget: ...  # ValueError naming the key (REQ-727)
def group_of(path: str, budget: Budget) -> Group | None: ...
def count_lines(data: bytes) -> int: ...
def check(sizes: Mapping[str, int], budget: Budget) -> list[Violation]: ...
def excess(sizes: Mapping[str, int], budget: Budget) -> list[FileExcess]: ...  # largest first
```

**Layer note (planner, ADR-0119).** `adapters` may not import `services`, so `adapters/git/ops.py` cannot import `services.sizebudget.count_lines` as tasks.md 3.1 says. The helper takes the matcher and the counting function as arguments:

```python
def tree_line_counts(
    cwd: str | Path,
    rev: str,
    match: Callable[[str], bool],
    count: Callable[[bytes], int],
) -> dict[str, int]: ...
```

`app/sizedebt.py` passes `lambda p: sizebudget.group_of(p, budget) is not None` and `sizebudget.count_lines`. One rule set stays. The helper runs `git ls-tree -r -z --full-tree <rev>`, keeps entries of type `blob` with mode `100644` or `100755` whose path `match` accepts, and feeds their blob ids to one `git cat-file --batch`; a git error raises (the detector's caller logs it).

**`src/beads_orch/app/sizedebt.py`** (new): the `Detector` `size-debt` (`trigger="pass"`, `output="candidate"`, `cap=1`, `applies` true when `size_budget` is set), its `detect` (base tip, `_tree_file` for the budget, `tree_line_counts`, `excess`, `check` for the `over` count, `candidate_text` of `services/debt.py` with the frame of Decision 4), the in-memory last-tip cache per repo, and `register_feature("size-debt", ..., module=__name__)`. `app/debt.py` registers the detector; `hooks.BUILTIN_FEATURE_MODULES` lists `beads_orch.app.sizedebt`.

**Refile placement (planner, REQ-713).** A detector may read journal, state, config and git, not `bd`, so it cannot see whether the candidate is still open. The refile-on-growth rule of Decision 5 therefore lives in `app/debt.file_findings`: for detector `size-debt`, a finding whose key is not open and whose `measured` is not greater than the stored `measured` of its entry is dropped (no ticket, entry unchanged). `measured` is written whenever the entry is written (filed or reused). Other detectors are unchanged.

**Configuration:** `platform/confkeys.py` and `platform/config.py` (the two keys, validation of REQ-730); `app/doctor.py` (the two warnings).

**Repo files:** `size-budget.toml` (entries generated by measuring the task's base, never copied from this ADR); `tests/unit/test_size_budget.py` (`test_req729_size_budget_holds`).

**Docs:** `docs/guide/how/size-debt.md` (feature `size-debt`), `docs/guide/how/debt.md`, `docs/agents/reviewer.md` (a raised budget needs a reason that holds), `docs/architecture.md` (rows for the two modules), `docs/extending.md` (the fourth detector), the configuration reference and the template `orch.toml` (the two keys, commented out), and a changelog fragment. `tests/fakes/agent` needs no change: no prompt or result field changes.

**Tests:** unit tests for the service (`test_req727_…`, `test_req728_…`), the repo ratchet, the config keys and doctor (`test_req730_…`), the boundary test listing `size-debt` (REQ-712); integration tests for `tree_line_counts` and the detector against a temporary git repo with the fake `bd` (`test_req731_…`, `test_req732_…`). Requirement tests are named `test_req<n>_…`.

## Migration

None required. Both keys are opt-in: with `size_budget` unset the detector does not run and nothing changes.

- **Configuration:** a workspace that wants the detector sets, per repo, `size_budget = "<repo-relative path>"` (and optionally `size_debt_target = <n>`, default 0) and adds that budget file to the repo.
- **State:** the `debt["size-debt"][<db>]["-"]` entry is new and carries the new field `measured` beside `ticket` and `filed`; no existing entry changes and no migration step runs.
- **Repo:** this repo adds `size-budget.toml` and its gate test; the workspace's `orch.toml` sets the keys in the Workflow follow-up.
