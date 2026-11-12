# ADR-0024: Approval policy, risk score and the review summary

Status: Accepted · Date: 2026-10-18 · Amended: 2026-10-18 (sticky policy labels, the decided head; see the Amendment section at the end), 2026-10-18 (the summary run's checkout is a throwaway clone, Decision 4 step 2) · Builds on ADR-0004 (stdlib-only runtime package), ADR-0013 (gate reuse, rerun, flaky records), ADR-0015/ADR-0016 (strategies, failure classes, tool lists), ADR-0018 (send-backs), ADR-0019 (integration branches, change merge, `merge_into`), ADR-0022 (run journal)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0026](0026-change-pipeline.md) (D3): human_approval forces a hold whatever the mode; merge pass skips forced tickets; [ADR-0030](0030-short-commands-and-manual-pause.md) (D3): orch approve records the approval; orch run merges it; [ADR-0047](0047-threat-model-measures.md) (D2): rule list gains loaded-file; [ADR-0079](0079-gate-backends.md) (D2): rule list gains gate-definition:<glob>. Edited in place: 2026-10-18 (beads-orch-aauo.50.1): summary run uses a throwaway clone, not a linked worktree (D4 step 2); 2026-10-18 (beads-orch-aauo.4): amendment A1-A8, sticky policy labels and the decided head (REQ-130/131); 2026-11-04 (beads-orch-zyob): skipped summaries (no role, paused provider) are retried (D4).

## Context

Merge approval is all-or-nothing per repo (`openspec/changes/approval-policy/proposal.md`, "Why"):

- **`require_approval = true`** stops every merge into the base branch at `ready-to-merge` until `orch approve`, even a one-line docs fix.
- **`require_approval = false`** stops nothing. This repo has run with `false` since 2026-10-07, so no human looked at the changes to the gate, the lock, signal handling or agent confinement before they landed.
- **Integration branches (ADR-0019)** cut approvals to one per change, but the human still sees only `orch approve <epic>` and a title.
- **orch already has the risk signals:** labels (`security-sensitive`), the paths and size of a diff, ADR, contract and config files, review rounds, send-backs and flaky gates. None of them feed the decision today.

Code facts this ADR fits (develop at a7c9bfe):

- `gitops.merge_or_hold(db, i, s)` computes `target = ticket_base(db, i, s)`. When `target == base_of(db) and C.repos[db].get("require_approval", True)`, it adds `ready-to-merge`, notifies "Ready to merge" (`<tid> (<db>): change <name> ready → orch approve <tid>` for a change epic found by `change_epic`, else `<tid> (<db>): <title>\n→ orch approve <tid>`) and logs `<tid>: ready to merge, waiting for approval`. Otherwise it calls `do_merge(db, tid, s, target)` and, on failure, `route_merge_failure`. Callers: `kinds.process_work` (no `review_role`), `kinds._merge_with_marker` (review approved), `archive.py` and `specs._change_merge` (the change epic).
- `loop._merge_pending_ready(s)` reads `approval = C.repos[db].get("require_approval", True)` per repo. For every open `ready-to-merge` ticket it skips `if approval and target == base_of(db)`, skips `needs-human` and `held_change`, and otherwise calls `do_merge`. A string `"policy"` is truthy, so today's code would treat it as `true`.
- `config.Config.load` does not validate `require_approval`. Any truthy value means `true` and any falsy value (`0`, `""`) means `false`. `reload_if_changed` keeps the old configuration when the new one raises.
- Per-repo keys `adr_dir`, `security_dir` and `schemas_dir` exist (`templates/orch-workspace.toml`, `templates/orch.toml`); `agents.render` reads them with default `""`.
- `state.tstate` defaults are `attempts`, `review_rounds`, `sendbacks`, `replans`, `history`, `findings` and `branch`.
  - `review_rounds` is incremented by `kinds.process_review` on `changes_requested` only, so it counts the reviews after the first one. Escalation and replans reset it to 0.
  - `sendbacks` is never reset (ADR-0018).
  - `gitops._record_flaky` logs, emits `gate_flaky`, appends `Gate flaky: …` to `history` (only when `st` is given) and files the flaky note. No state field counts flaky gates.
- `agents.run_agent(db, tool, prompt, cwd, tid, add_dirs=(), *, keep_role_labels=False, role=None, attempt=None) -> (ok, res, meta)` snapshots the ticket's `HOLD_LABELS` and `role:` labels and restores them after the run. The journal takes the agent line's `kind` from `C.roles[role]["kind"]` (ADR-0022).
- The result file's `summary` field is already a known string field (docs/architecture.md, "Agent contract"); `orch-agent result --summary` writes it.
- Kinds are processors in `hooks.KINDS`, called for a ticket whose `role:` label names a role with that `kind`. `loop.AGENTLESS_KINDS = {"delegate", "openspec-archive"}`. No kind runs without a ticket.
- The answerer runs with the read-only tool `claude-opus-readonly` (`--allowedTools Read,Glob,Grep,Write`, `--disallowedTools Bash,Edit,NotebookEdit`) in the snapshot root.
- `orch status` prints `   Ready to merge: <ids>` per repo (`cli._inflight_lines`). `orch pending` prints `<id> (<db>): <title>` per waiting ticket. `orch logs` replaces non-printable characters with `?`.

This ADR records Decisions 1–5 of `openspec/changes/approval-policy/design.md` (delta specs `merge-approval` and `change-integration`), the weights table and the two rejected alternatives. It also settles what the design leaves open: the module and its imports, the exact API, the factor and rule definitions, config validation, the decision's lifecycle and state, the change merge, the `summary` kind, the output formats and the security boundary.

**Contract changes:**

- `orch.toml`: the value `"policy"` for `[repos.<db>] require_approval`, which now rejects every value except `true`, `false` and `"policy"`; the optional table `[repos.<db>.approval]` (`threshold`, `labels`, `paths`, `max_diff_lines`); the role name `summary` with the new kind `summary`.
- One bundled prompt, `summary.md`, with six new placeholders that only it uses.
- The result-file field `summary` gets a second use: for the `summary` kind it carries the review summary. No new result-file field.
- Three ticket state fields: `approval`, `approval_summary` and `flaky_gates`.
- A Beads comment on the waiting unit, new log lines, and new lines in `orch status`, `orch pending` and the ready-to-merge notification.

No new event and no new command.

## Decision

### 1. `require_approval` takes a third value

`[repos.<db>] require_approval` accepts `true`, `false` and `"policy"`. Missing means `true`, as today.

- `true`: every merge into the base branch waits for `orch approve`. Unchanged.
- `false`: no merge waits. Unchanged.
- `"policy"`: the rules and the risk score of Decision 2 decide per merge into the base branch.

Keeping one key avoids two settings that can contradict each other. The bools keep their meaning, so existing configs that use bools behave exactly as before.

**Validation** (`config._check_approval(repos)`, called by `Config.load` after `_check_gate_keys`; it raises `ConfigError` with the exact messages below):

| Condition | Message |
|---|---|
| `require_approval` is not `True`, `False` or `"policy"` (also `1`, `0`, `"yes"`, `"true"`) | `orch.toml: [repos.<db>] require_approval must be true, false or "policy", got <v!r>` |
| `approval` is present and not a table | `orch.toml: [repos.<db>.approval] must be a table, got <v!r>` |
| an unknown key in the table | `orch.toml: [repos.<db>.approval] unknown key <k!r>; known: labels, max_diff_lines, paths, threshold` |
| `threshold` not an `int` (a `bool` is not) or `< 0` | `orch.toml: [repos.<db>.approval] threshold must be an integer >= 0, got <v!r>` |
| `labels` not a list, or an element not a non-empty `str` | `orch.toml: [repos.<db>.approval] labels must be a list of non-empty strings, got <v!r>` |
| `paths` not a list, or an element not a non-empty `str`, or one starting with `/` or containing a `..` path segment | `orch.toml: [repos.<db>.approval] paths must be a list of repo-relative glob patterns, got <v!r>` |
| `max_diff_lines` not an `int` (a `bool` is not) or `< 1` | `orch.toml: [repos.<db>.approval] max_diff_lines must be an integer >= 1, got <v!r>` |
| with `"policy"`: `adr_dir`, `security_dir` or `schemas_dir` is not a `str`, is absolute, or has a `..` segment | `orch.toml: [repos.<db>] <key> must be a repo-relative path when require_approval = "policy", got <v!r>` |

- **Defaults** live in `config.APPROVAL_DEFAULTS = {"threshold": 40, "labels": ["security-sensitive"], "paths": [], "max_diff_lines": 400}`. A missing table or a missing key takes its default. `labels = []` turns the label rule and the label weight off.
- **A table without `"policy"`** is allowed and validated the same way, but not used. A typo cannot hide until the mode is switched, and a workspace can prepare its settings before it switches.
- **Exit code:** `orch run` and every other `needs_config` command exit 2 on the `ConfigError` before any `bd` write (`cli.main`, as for other load errors). `orch doctor` reports it as a `fail` line of its `config` check (ADR-0023).
- **Reload:** `reload_if_changed` applies all of this. An invalid new file keeps the previous configuration and logs `config reload failed: …`. A valid new file takes effect at the next merge decision. Decisions already stored stay until their fingerprint changes (Decision 6).
- **BREAKING (behaviour)** for configs whose `require_approval` is neither a bool nor `"policy"`. They no longer load; today `1` or `"yes"` counted as `true` and `0` or `""` as `false`. Task 2.1 adds a `changed` fragment that names the fix (write `true` or `false`).
- **Reading the mode:** both read sites use `approval.mode(db) -> bool | Literal["policy"]`, which returns `C.repos[db].get("require_approval", True)`. Because the value is validated at load, no other place compares truthiness.

### 2. Inputs, rules and score in `approval.py`

**Module:** `src/beads_orch/approval.py` (new). It imports:

- the standard library: `dataclasses`, `datetime`, `fnmatch`, `hashlib`, `json`, `pathlib.PurePosixPath`, `typing`;
- `config`: `C`, `APPROVAL_DEFAULTS`, `base_of`, `key`, `repo_path`;
- `util`: `git`, `log`;
- `beads`: `bd`, `issue`, `labels`, `all_issues` (new: `bd list --all --limit 0 --json`, the list as `open_issues` parses it, without the status filter; `None` from `bd` raises `RuntimeError`);
- `state`: `tstate`.

It must not import `gitops`, `agents`, `kinds`, `hooks`, `notify`, `journal`, `specs`, `loop` or `cli`. `gitops`, `kinds`, `loop` and `cli` import it. Dependency order: `config`/`util` ← `beads` ← `state` ← `journal` ← `approval` ← `gitops` ← `agents`/`doctor` ← `kinds` ← `loop`/`cli`. `approval` knows nothing of integration records: `gitops` builds the `Unit` (below) with `change_epic` and `ticket_base`, so there is no cycle. Labels, notifications and merges stay in `gitops`.

**API:**

```python
Mode = bool | Literal["policy"]

RULES = (
    "label",
    "path",
    "diff-size",
    "adr-dir",
    "security-dir",
    "schemas-dir",
    "orch-toml",
    "inputs-unavailable",
)
FACTORS = (
    "labels",
    "paths",
    "contract-files",
    "dependency-manifest",
    "diff-size",
    "review-rounds",
    "send-backs",
    "flaky-gate",
    "untested-code",
)


@dataclass(frozen=True)
class Unit:
    db: str
    id: str  # the ticket, or the change's epic
    kind: str  # "ticket" | "change"
    branch: str  # the ticket's feature branch, or the change's integration branch
    tickets: tuple[str, ...]  # ticket: (id,); change: the epic, then its tickets (Decision 5)


@dataclass(frozen=True)
class Policy:
    threshold: int
    labels: tuple[str, ...]
    paths: tuple[str, ...]
    max_diff_lines: int
    # (rule, dir) for adr-dir, security-dir, schemas-dir; non-empty dirs only
    contract_dirs: tuple[tuple[str, str], ...]
    # "orch.toml", plus the loaded orch.toml's repo-relative path if inside the repo
    config_files: tuple[str, ...]


@dataclass(frozen=True)
class FileStat:
    path: str  # repo-relative POSIX path
    lines: int  # added + deleted; 0 for a binary file
    binary: bool


@dataclass(frozen=True)
class Inputs:
    tip: str  # commit of refs/heads/<unit.branch>
    merge_base: str  # git merge-base of base and tip
    labels: frozenset[str]  # union over unit.tickets
    files: tuple[FileStat, ...]  # sorted by path
    review_rounds: int  # sum over unit.tickets
    sendbacks: int  # sum over unit.tickets
    flaky: bool  # any flaky_gates > 0 over unit.tickets


@dataclass(frozen=True)
class Decision:
    human: bool
    score: int | None  # None when the inputs could not be gathered
    threshold: int
    rules: tuple[str, ...]  # matched rules as printed, in RULES order
    contributions: tuple[tuple[str, int], ...]  # factors with points > 0, largest first
    error: str | None = None


class InputsError(Exception):
    """An input could not be gathered; the message is orch's own short text."""


def mode(db: str) -> Mode: ...
def policy(db: str) -> Policy: ...
def inputs(db: str, unit: Unit, s: dict) -> Inputs: ...  # raises InputsError
def decide(inputs: Inputs, cfg: Policy) -> Decision: ...  # pure
def fingerprint(tip: str, cfg: Policy) -> dict: ...  # {"tip": tip, "config": <16 hex>}
def evaluate(
    db: str, unit: Unit, s: dict, *, sticky: bool = False
) -> tuple[Decision | None, bool]: ...
def needs_human_approval(db: str, unit: Unit, s: dict) -> bool: ...
def stored(s: dict, db: str, tid: str) -> dict | None: ...  # the state entry "approval", read-only
def decision_text(entry: dict) -> str: ...  # Decision 7
def clean(text: str) -> str: ...  # Decision 7
```

**`inputs(db, unit, s)`** gathers, in this order:

1. **Commits.** `tip = git rev-parse --verify refs/heads/<unit.branch>^{commit}` and `merge_base = git merge-base refs/heads/<base> <tip>` with `base = base_of(db)`, both via `util.git(..., cwd=repo_path(db), check=False)`.
2. **Diff.** `git diff --numstat -z --no-renames <merge_base> <tip>`. That is the diff `base...branch`, pinned to the two commits just read. Records are `<added>\t<deleted>\t<path>\0`.
   - A binary file shows `-\t-`. It counts with `lines = 0` and `binary = True`, and its path counts for every path rule and factor.
   - `--no-renames` lists a rename as a deletion and an addition, so both paths count.
   - A record that does not parse is an `InputsError`.
3. **Labels.** For a ticket, `labels(issue(db, id))`. For a change, the rows of `all_issues(db)` whose id is in `unit.tickets` (labels of list rows).
4. **State.** For each id in `unit.tickets`, the entry `s["tickets"].get(key(db, id))`. A missing or non-dict entry counts 0. An `int` field that is not an `int`, or is a `bool` or negative, counts 0. `review_rounds` and `sendbacks` are summed. `flaky` is true when any entry has `flaky_gates > 0`. `inputs` never creates a ticket entry.

A non-zero git exit, an `OSError`, `subprocess.TimeoutExpired` (git calls take `timeout=60`), a `bd` failure (`None`, `RuntimeError`, `json.JSONDecodeError`) or an empty `tip` raises `InputsError` with a short fixed reason: `branch <name> not found`, `git merge-base failed`, `git diff failed`, `git diff output not understood`, `bd failed`.

**Path classes** (fixed module constants; matching is case-sensitive on the POSIX path, the basename is `PurePosixPath(path).name`):

- **Contract dir:** the path equals the directory or starts with `<dir>/`. The directory is normalised: a leading `./` and trailing `/` are stripped. An empty or missing `adr_dir`, `security_dir` or `schemas_dir` means no rule for it.
- **Config file:** the path equals an entry of `Policy.config_files`. That is `orch.toml` at the repo root, plus `C.path` relative to `repo_path(db)` when the loaded `orch.toml` lies inside this repo. An `orch.toml` deeper in the tree, such as a test fixture, does not count.
- **Dependency manifest:** `fnmatch.fnmatchcase(basename, p)` for any `p` in `MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg", "requirements*.txt", "Pipfile", "Pipfile.lock", "poetry.lock", "uv.lock", "package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile", "Gemfile.lock", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json", "composer.lock")`, at any depth.
- **Test file:** a directory segment in `TEST_DIRS = ("tests", "test", "__tests__", "spec", "specs")`, or a basename matching `TEST_FILES = ("test_*", "*_test.*", "*.test.*", "*.spec.*", "*Test.*", "*Tests.*", "conftest.py")`.
- **Code file:** not a test file, and the suffix (`PurePosixPath(path).suffix`, lower-cased) is in `CODE_SUFFIXES = (".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift", ".sh", ".bash", ".ps1", ".sql")`.
- **`paths` patterns:** `fnmatch.fnmatchcase(path, pattern)` against the full repo-relative path. `*` also matches `/`, so `src/beads_orch/*` covers every file below that directory, and `*gitops.py` matches at any depth. `PurePosixPath.match` is not used, because it matches relative patterns from the right, which surprises.

**Rules** (`decide`). Each match adds one rule string. A rule match needs a human whatever the score.

| Rule | Matches when | Printed as |
|---|---|---|
| `label` | a configured label is in `inputs.labels` | `label:<name>`, one per matched label, sorted |
| `path` | a file matches a configured pattern | `path:<pattern>`, one per matched pattern, in config order |
| `diff-size` | the sum of `lines` `> max_diff_lines` | `diff-size:<n>><max>`, e.g. `diff-size:512>400` |
| `adr-dir`, `security-dir`, `schemas-dir` | a file lies in that directory | `adr-dir:docs/adr` (the directory as normalised) |
| `orch-toml` | a file is a config file | `orch-toml:<path>` |
| `inputs-unavailable` | `inputs` raised (`evaluate` only, never `decide`) | `inputs-unavailable:<reason>` |

**Weights** (the factor names are those in `contributions`):

| factor | points |
|---|---|
| configured label on any ticket | 40 |
| configured path touched | 30 (once) |
| ADR, security, schema dir or `orch.toml` touched | 25 (once) |
| dependency manifest touched (`pyproject.toml`, `package.json`, `go.mod`, …) | 20 |
| diff size | 1 per 25 changed lines, at most 30 |
| review rounds beyond the first | 5 each, at most 15 |
| send-backs | 10 each, at most 20 |
| flaky gate in the unit | 10 |
| code files changed without a test file changed | 10 |

| Factor name | Table row | Exact rule |
|---|---|---|
| `labels` | configured label on any ticket | 40 once, when any configured label is present |
| `paths` | configured path touched | 30 once |
| `contract-files` | ADR, security, schema dir or `orch.toml` | 25 once, for any of the four |
| `dependency-manifest` | dependency manifest touched | 20 once |
| `diff-size` | diff size | `min(30, total_lines // 25)`, rounded down: 24 lines give 0, 25 give 1, 750 or more give 30 |
| `review-rounds` | review rounds beyond the first | `min(15, 5 * review_rounds)`. `review_rounds` counts the reviews that requested changes, so a ticket approved at its first review adds 0. For a change it is the sum over its tickets |
| `send-backs` | send-backs | `min(20, 10 * sendbacks)` |
| `flaky-gate` | flaky gate in the unit | 10 once |
| `untested-code` | code without tests | 10 when at least one code file and no test file is in the diff |

- **Score:** the sum of the points.
- **`human`:** `bool(rules) or score >= threshold`.
- **`contributions`:** the factors with points > 0, sorted by points (descending) and then by `FACTORS` order. The "three largest contributors" are its first three entries.
- **Determinism:** `decide` reads only its arguments: no clock, no environment, no I/O. The same `Inputs` and `Policy` always give the same `Decision`.

Worked examples (threshold 40):

- **README, 12 lines, no label:** no rule; all factors 0, because `.md` is not code. Score 0, so it merges.
- **`security-sensitive` ticket:** rule `label:security-sensitive`, `labels` 40. It waits whatever else holds.
- **Rework:** 3 reviews (`review_rounds = 2`) give 10, one send-back gives 10, 400 lines of code give `diff-size` 16, and no test change gives `untested-code` 10. Score 46 ≥ 40, so it waits without a rule.

The default threshold of 40 means that a configured label alone already needs a human through its rule, and that a medium diff with rework reaches the threshold.

**The flaky marker.** `gitops._record_flaky` increments `st["flaky_gates"]` (an `int`, created at 0 when missing, never reset) whenever it gets a `st` dict, next to its `history` line. The attempt gate (`kinds.process_work`) and both merge gates (`do_merge`, `_merge_change`) already pass `st`. `history` text is never parsed for the score. Flaky gates recorded before this change count 0. That under-scores by at most 10 points for old tickets.

### 3. Both merge paths decide through one function

**`approval.evaluate(db, unit, s, *, sticky=False) -> (decision, new)`** is the only decision function:

- For mode `true` or `false` it returns `(None, False)` and touches nothing. The caller holds for `true` and merges for `false`, as today.
- For `"policy"`:
  1. With `sticky=True` and a stored entry with `human is True`, it returns that decision with `new = False` and runs no git command.
  2. It reads `tip` (as in `inputs`). If that fails, it goes to step 5.
  3. If the stored entry's `fingerprint` equals `fingerprint(tip, policy(db))`, it returns the stored decision with `new = False`.
  4. Otherwise it runs `decide(inputs(db, unit, s), policy(db))`, stores it (Decision 6) and returns it with `new = True`.
  5. **On `InputsError`** it stores and returns `Decision(human=True, score=None, threshold=…, rules=("inputs-unavailable:<reason>",), contributions=(), error=<reason>)` with `new = True`, unless the stored entry has the same `error` and `tip`. Then `new = False`, so a broken repo is not notified on every poll. A missing input fails closed to a human.
- `fingerprint` is `{"tip": tip, "config": sha256(json.dumps(asdict(cfg), sort_keys=True)).hexdigest()[:16]}`. A changed branch tip (rework after a send-back, a base merge into the branch) or a changed policy triggers a new decision.

**`needs_human_approval(db, unit, s) -> bool`** is the bool view: `True` for mode `true`, `False` for `false`, else `evaluate(db, unit, s)[0].human`. Code that only needs the answer (tests, plugins) uses it.

**`gitops`** gets:

- `merge_unit(db, i, s) -> approval.Unit` builds the unit for a merge into the base branch.
  - For a change epic (`change_epic(db, tid, s)` is not `None`): `kind = "change"`, `branch = rec["integration_branch"]`, and `tickets` as in Decision 5.
  - Else: `kind = "ticket"`, `branch = tstate(s, db, tid)["branch"] or branch_name(i)`, `tickets = (tid,)`.
- `hold_for_approval(db, i, s, *, sticky=False) -> tuple[bool, approval.Decision | None]`. Precondition: `ticket_base(db, i, s) == base_of(db)`. It calls `approval.evaluate(db, merge_unit(db, i, s), s, sticky=sticky)` and:
  - mode `true`: adds `ready-to-merge`, notifies and logs exactly as today, and returns `(True, None)`;
  - mode `false`: returns `(False, None)`;
  - `"policy"` and `decision.human`: adds `ready-to-merge`. When `new`, it also logs the waiting line (Decision 7) and starts the summary (Decision 4) or notifies (Decision 7). It returns `(True, decision)`;
  - `"policy"` and not `decision.human`: returns `(False, decision)`.

**`merge_or_hold(db, i, s)`:**

```python
target = ticket_base(db, i, s)
decision = None
if target == base_of(db):
    held, decision = hold_for_approval(db, i, s)
    if held:
        return
ok, why, kind = do_merge(db, tid, s, target)
if ok and decision is not None:
    log(f"{tid}: merged automatically, score {decision.score} < {decision.threshold}")
elif not ok:
    route_merge_failure(db, i, s, why, kind)
```

**`loop._merge_pending_ready(s)`**, per open `ready-to-merge` ticket `x` of repo `db`:

1. `target = ticket_base(db, x, s)`.
2. If `target == base_of(db)` and `approval.mode(db) is True`, skip it (as today).
3. If `"policy"` and `approval.stored(s, db, tid)` has `human is True`, skip it. **A unit decided "human" stays waiting** until `orch approve` merges it or a new `merge_or_hold` for it (after rework) decides again. A changed threshold or label list does not release units already waiting. This answers the design's open point: `_merge_pending_ready` never re-decides or auto-merges such a unit.
4. Skip `needs-human` and `held_change` (as today).
5. If `target == base_of(db)` and `"policy"`: `held, decision = gitops.hold_for_approval(db, i, s, sticky=True)`. If held, continue.
6. `do_merge`. On success with a `decision`, log the `merged automatically` line; on failure, `route_merge_failure` (as today).

Step 5 decides tickets that wait without a stored decision (for example from before a switch from `true` to `"policy"`, see Migration), and retries automatic merges that failed with a waiting kind (`moved`, `change`), reusing their stored decision when the tip has not changed.

**`orch approve`** is unchanged. It calls `do_merge` for a `ready-to-merge` unit whatever the stored decision says, after `preflight.shell_check`. The human always overrides the policy.

### 4. The review summary: a `summary` kind for a configured role

**A kind, configured as a role.** The role is `[roles.summary]` with `kind = "summary"`, like the review roles:

```toml
[roles.summary]
kind = "summary"
tool = "claude-opus-readonly"   # or tools = [...]; read-only tools only
prompt = "summary.md"
```

- `tool`/`tools`, `prompt`, `notes` and `reference` mean what they mean for other roles. `level` is ignored, because a summary is not dispatched by level.
- The role name `summary` is fixed. orch looks up `C.roles.get("summary")`, as it looks up `plan`/`system-plan` by name.

"Prefer configuration over a new kind" is followed as far as it goes: the tool, the prompt and whether summaries run at all are configuration. A new kind is still needed. Every existing kind is a processor for a ticket that carries its role label, and the summary has no ticket (the rejected alternative below). `review` and `answer` would route the result by `approved`/`changes_requested` or by answer fields and would change ticket state.

**Validation** (`config._check_role_tools` neighbour, `_check_summary_role`):

- `[roles.summary]` with a `kind` other than `"summary"` raises `orch.toml: [roles.summary] kind must be "summary", got <v!r>`.
- Another role with `kind = "summary"` raises `orch.toml: [roles.<name>] kind "summary" is only allowed for the role named summary`.

**Registration.** `kinds.py` registers `@kind("summary")` with a guard processor. A ticket that somehow carries `role:summary` gets `needs_human(db, tid, "role summary runs without tickets")` and nothing else. `summary` is not added to `AGENTLESS_KINDS`.

**Only under `"policy"`.** Summaries run only for units that the policy decided "human". Mode `true` keeps its exact behaviour and gets no summary runs, so existing workspaces pay for no new agent runs. Summaries for `true` are a non-goal.

**When.** The summary is not part of the merge step:

1. **At the hold.** `hold_for_approval`, on a new "human" decision, sets the unit's `approval_summary`:
   - `status = "skipped"`, reason `no summary role configured`, when `C.roles` has no `summary`;
   - else unchanged, when an entry with `status = "done"` and the same `tip` exists (a re-decision after a config change reuses the text);
   - else `status = "pending"` with that `tip`.
2. **Loop step.** `loop._summarize_waiting(s, stop)` runs right after `_merge_pending_ready(s)` and its `save_state(s)` in every loop iteration, before `read_ready()`.
   - It walks `s["tickets"]` in key order and handles each entry that `approval.summary_retry_due` accepts: `"pending"`; `"skipped"` with reason `no summary role configured` once a `summary` role exists; and `"skipped"` with reason `no available tool (provider paused)` once a `summary` role exists (the retry is taken only when `kinds.summary_tool_free` finds a tool of that role that is not paused). A skipped status is therefore not final; a `failed` status is. `stop()` is checked before each run, and `save_state(s)` is called after each.
   - A paused skip that is still paused at a later pass changes nothing: no state write, no log line, no notification. Only the first skip of a pause notifies.
   - Before the run it checks that the unit is open, has `ready-to-merge`, and that `approval.human is True` with the same `tip`. Otherwise it records `skipped`, reason `no longer waiting`, and sends no notification.
   - A crash or a second Ctrl+C during the run leaves `pending`, and the next start runs it again. No running marker is written, because the unit is not a dispatched ticket.

Running the summary inside `merge_or_hold` would lengthen the review processor's step and nest an agent run inside another kind's processor. A summary ticket would go through dispatch order and WIP limits (rejected alternative).

**Once per unit and tip.** One run per (unit, branch tip), never per approval attempt, poll or merge retry. A new tip means new code after a send-back, so the old text would describe the wrong diff. This is bounded by `max_sendbacks` + 1 runs per unit. No retry of a failed run. Amended 2026-11-04 (beads-orch-zyob): the retry of a summary is not limited to `pending`. The two skipped statuses above (no summary role, paused provider) are retried at the loop step as described there, so a unit that waited before a summary role was added, or while its provider was paused, gets its summary at the next pass that can run it. The displayed reason never says `no summary role configured` while such a role exists. A `failed` run and an empty or invalid result stay final.

**Notifications.** The hold notifies once with the score, rules and whatever summary lines exist. Each summary run that records an outcome (`done`, `failed` or `skipped`) notifies again with the same `Ready to merge` title and the lines of its outcome. A retry that still finds no tool sends nothing.

**The run** (`kinds.summarize(db: str, tid: str, s: dict) -> None`):

1. **Tool:** `tool = pick_tool(s, db, tid, rc)`. With `None` (every provider paused), it records `skipped`, reason `no available tool (provider paused)`, and notifies. The summary does not wait for a pause, so the human is not held up; the loop retries it once a tool of the role is free (see Loop step).
2. **Checkout:** `gitops.summary_worktree(db, unit, tip)`, a context manager (new; the name is kept although it yields a clone). It yields a detached throwaway clone of the commit `tip` at `C.wt_root / db / ("_summary-" + slug(tid))`, with the same confinement check as `_change_worktree`:
   - A leftover directory at that path is removed with `shutil.rmtree` (a symlink is unlinked) before the clone.
   - `git clone --quiet --shared --no-checkout <repo> <path>` (objects shared with the repository through alternates, no files written yet), then `git remote remove origin` in the clone.
   - `git checkout --quiet --detach <tip>`, then `git fetch --quiet --no-tags <repo> +refs/heads/*:refs/heads/*`, so the clone has its own copies of the branch refs and `git diff $BASE...$BRANCH` works there. The checkout comes first because `fetch` refuses to update a checked-out branch.
   - In `finally`, the clone is removed the same way (`shutil.rmtree`, a symlink unlinked).

   **Why a clone and not a linked worktree** (amended 2026-10-18, beads-orch-aauo.50.1): a linked worktree shares `refs/heads` with the repository, so a summarizer's `git branch -f` or `git update-ref` there moved the repository's real branches (found by beads-orch-aauo.19, REQ-132 (a)). In the clone, anything the agent commits, moves or creates changes only the clone's own refs and is discarded with it. The objects it may write go to the clone's object directory, not the repository's.

   The same applies to tickets and changes. The ticket's own worktree is never touched, and anything the agent writes is discarded.
3. **Prompt:** `render(rc, db, refs, TICKET=tid, BRANCH=unit.branch, BASE=base_of(db), RESULT_PATH=str(result_path(cwd)), UNIT=…, UNIT_KIND=…, UNIT_TICKETS=…, DIFF_STAT=…, DIFF=…, DECISION=…)`. The placeholders are listed below.
4. **Run:** `run_agent(db, tool, prompt, cwd, tid, refs, role="summary", attempt=None)`. The guarded labels of the unit (`ready-to-merge` among them) are restored as for any run. The journal writes one agent line (two with ADR-0015's free continuation) with `role = "summary"`, `kind = "summary"` and `attempt = null` (ADR-0022). No attempt is counted, and `note_run` is not called.
5. **Result:** valid when `res` is a dict, `res.get("status") == "done"` and `res.get("summary")` is a `str` that is not empty after `strip()`. No other field is read.
   - The text is cleaned (`approval.clean`).
   - If it is longer than 4000 characters, it is cut to the first 4000 and `\n[cut by orch at 4000 characters]` is appended.
   - It is stored with `status = "done"`, `text`, `tool` and `at`.
6. **Beads comment:** `beads.comment_add(db, tid, text)` (new) runs `bd comments add <tid> <body>` as an argument list. The body is `"Review summary (agent-written, not used for the approval decision):\n\n" + text`, so it never starts with `-`. A failed `bd` call is logged as `<tid>: could not add the summary comment: <type>`, and the state copy is kept.
7. **Failure:** a run with `ok` false, a result that is not valid, or a run that raises `Exception` records `status = "failed"` with a reason:
   - `agent run failed (<meta["kind"]>)`;
   - `no valid result`;
   - `empty summary`;
   - `run raised <type>`.

   A `quota` or `network` class is recorded the same way and pauses nothing: `handle_unavailable` would reopen the unit. The next ticket run of that provider pauses it as usual. The unit keeps waiting in every case. The summary never unblocks or blocks anything.
8. **Notification:** steps 1, 5 and 7 then send the deferred ready-to-merge notification (Decision 7) and log `<tid>: summary <status>` (plus `: <reason>` for `failed`/`skipped`).

**Prompt `summary.md`** (bundled; overridable like any prompt). Its first line is:

`You are the **change summarizer** for $UNIT in repo `$REPO`. You write a short review summary for the human who approves the merge of `$BRANCH` into `$BASE`. You change NOTHING.`

The prompt asks for what changed and why, then the biggest risk points, in about half a page and at most one page. It asks the agent to answer with `$ORCH result` and the JSON `{"status": "done", "summary": "<text>"}` on stdin, and states that the summary is shown to a human next to the score and does not decide anything.

**New placeholders** (only `summary.md` uses them; `render` gets them as keyword arguments):

| Placeholder | Value |
|---|---|
| `$UNIT` | the unit id (ticket or epic) |
| `$UNIT_KIND` | `ticket` or `change` |
| `$UNIT_TICKETS` | one line `- <id>: <title>` per ticket of the unit; titles `clean`ed and cut to 120 characters; at most 50 lines, then `- … and <n> more` |
| `$DIFF_STAT` | `git diff --stat=200 --stat-count=200 <merge_base> <tip>`, cut to 8000 characters |
| `$DIFF` | `git diff --no-color <merge_base> <tip>`, cut to 60000 characters, then `\n[diff cut by orch at 60000 characters; read the files in the working directory]` |
| `$DECISION` | `approval.decision_text(entry)` (Decision 7) |

The diff is in the prompt because a read-only tool has no shell for `git diff`.

**State** (unit's ticket entry, `approval_summary`):

```json
{"status": "pending|done|failed|skipped", "tip": "<sha>", "text": "<str>|null",
 "reason": "<str>|null", "tool": "<str>|null", "at": "<ISO 8601 UTC>"}
```

**Read-only plus the result file.** orch cannot enforce what a configured tool may do. Enforcement comes from three things:

- the bundled templates configure a read-only tool;
- the run happens in a throwaway detached clone with its own branch refs (step 2);
- the unit's guarded labels are restored after the run.

`docs/extending.md` states that alternatives in `tools` must be read-only (as for the answerer).

### 5. Change merges

Per ADR-0019, a change's tickets merge into the integration branch without approval (`ticket_base` ≠ base, so `hold_for_approval` is never called for them). Only the epic's change merge into the base branch is decided. With `"policy"`, `merge_unit` gives `kind = "change"`:

- **Branch:** `rec["integration_branch"]`. The diff is `git diff <merge_base> <tip>` of base and that branch, the change's whole diff.
- **Tickets:** the epic, then the sorted union of the record's planned tickets (`rec["tickets"]` keys, ADR-0012/0019) and every id below the epic (id prefix `<epic>.`) from `all_issues(db)`, closed ones included, and the archive ticket. Review tickets below the epic are included; they carry no configured label in practice and their state has no review rounds.
- **Labels** are the union over these tickets. **Review rounds and send-backs** are summed, and the **flaky gate** counts when any of them, or the epic's own merge gate entry, has `flaky_gates > 0`.
- **The decision, its summary and its state** live in the epic's ticket entry. `orch approve <epic>` merges a held change.
- **Log:** an automatic change merge logs `<epic>: merged automatically, score <n> < <threshold>` after `_merge_change` succeeded.

ADR-0019 is not amended: its change merge already "follows `require_approval`", and `"policy"` is a value of that key.

### 6. The decision's lifecycle and state

**When it is computed:** at most once per (unit, branch tip, policy digest).

- `merge_or_hold` evaluates on every call. A call with an unchanged fingerprint reuses the stored decision.
- `_merge_pending_ready` evaluates only units without a stored "human" decision (Decision 3).

**State entry `approval`** (unit's ticket entry: the ticket, or the epic for a change):

```json
{"v": 1, "human": true, "score": 55, "threshold": 40,
 "rules": ["adr-dir:docs/adr"],
 "contributions": [["contract-files", 25], ["diff-size", 18], ["review-rounds", 10]],
 "fingerprint": {"tip": "<sha>", "config": "<16 hex>"},
 "decided_at": "2026-10-18T09:12:03Z", "error": null}
```

- **Written** by `evaluate` on a new decision (human or automatic). It replaces the previous entry, and only the latest decision is kept. The log keeps the history.
- **Reading:** an entry whose `v` is not 1, or that has the wrong shape, counts as absent. That is never "automatic", because `evaluate` then decides afresh.
- **Not removed** after the merge; closed tickets keep their entries as today. Older versions ignore `approval`, `approval_summary` and `flaky_gates`.

**Log lines** (word for word):

| When | Line |
|---|---|
| new "human" decision | `<tid>: ready to merge, waiting for approval (score 55/40; rules: adr-dir:docs/adr)`. Without a rule: `(score 46/40; rules: none)`. On an input error: `(score unavailable: <reason>)` |
| mode `true` | `<tid>: ready to merge, waiting for approval` (unchanged) |
| automatic merge succeeded | `<tid>: merged automatically, score 23 < 40` (after `do_merge`'s own `merged into` line) |
| automatic merge failed | the existing `route_merge_failure` lines; no decision line |
| summary step | `<tid>: summary done`, `<tid>: summary failed: <reason>`, `<tid>: summary skipped: <reason>` |

### 7. Visibility

**`approval.decision_text(entry) -> str`**, used everywhere a decision is shown:

- `score 55/40; rules: adr-dir:docs/adr; top: contract-files 25, diff-size 18, review-rounds 10`
- `rules: none` without a rule;
- `top:` lists at most three contributions and is omitted without any;
- with `error`: `score unavailable (<error>); rules: inputs-unavailable:<error>`.

**`orch status`:** below `   Ready to merge: <ids>` (`cli._inflight_lines`), one line per listed id that has a stored `approval` entry with `human is True`: `     <tid>: <decision_text>`. Tickets waiting under mode `true` get no extra line.

**`orch pending`:** after each open row `<id> (<db>): <title>` that has a policy entry:

```
x-1 (beads-orch): Tighten the gate shell
   score 55/40; rules: adr-dir:docs/adr; top: contract-files 25, diff-size 18, review-rounds 10
   Summary (agent-written, not used for the decision):
     <summary lines, each indented by five spaces>
```

The summary block depends on the status:

- `pending`: `   Summary not written yet.`
- `failed` or `skipped`: `   No summary available (<reason>).`
- no entry: nothing (mode `true`).

Closed rows are unchanged.

**Notification** (title `Ready to merge`), sent once per new "human" decision:

- right away when the summary is `skipped` at the hold;
- else by the summary step when it ends (`done`, `failed`, or `skipped` for a paused tool);
- never for `skipped`/`no longer waiting`.

```
<tid> (<db>): <title>                     (a change: <tid> (<db>): change <name> ready)
score 55/40; rules: adr-dir:docs/adr
<first summary line>
<second summary line>
<third summary line>
→ orch approve <tid>
```

- The summary lines are the first three non-empty lines of the stored text, each cut to 200 characters.
- Without a summary, the lines are replaced by `no summary available`.
- Mode `true` notifications are unchanged.

**Terminal escapes.** `approval.clean(text)` keeps `\n`, turns `\t` into a space, drops `\r`, and replaces every other character for which `str.isprintable()` is false with `?`, as in `orch logs`. It runs on the summary at intake (state and comment) and again at every display (`orch pending`, notification). It also runs on titles in `$UNIT_TICKETS` and in the notification. Rule strings come from `orch.toml` and git paths; `decision_text` cleans them too.

### 8. The decision uses no agent output

The rules and the score use only:

- **labels** read from Beads;
- **git diff statistics** (`--numstat` paths and line counts) of commits orch pins;
- **orch's own state counters** (`review_rounds`, `sendbacks`, `flaky_gates`).

They never use agent output: not the result file (no field, including the review verdict text, `findings` or the summary), not transcripts, logs or ticket text, and not the summary of Decision 4. The summary is written after the decision, is stored apart from it, and no code path reads it into `Inputs`.

- **Fail closed:** a missing input (git error, `bd` error, missing branch) fails closed to "human" with the rule `inputs-unavailable` (Decision 3).
- **Labels agents can reach:** the policy labels of a `"policy"` repo join the guarded labels of `agents.guarded_state`. A run that adds or removes a configured approval label on its own ticket gets it restored, like `ready-to-merge`. That is, `owned` also includes `lb in approval.policy(db).labels` when `approval.mode(db) == "policy"`. `agents` already imports `gitops`, so importing `approval` adds no cycle.

### Non-goals

- Pushing branches or opening pull/merge requests (`beads-orch-4tn5`).
- Learning weights from history, or per-repo weight tables.
- Changing ticket merges into an integration branch (they stay automatic).
- Summaries for mode `true`, a summary command, or re-running a failed summary.
- A new event for decisions (plugins see `notify` and `merged`).
- Changing this repo's `require_approval` (it stays `false`; decision of 2026-10-17).

## Rejected alternatives

- **A new key `approval = "always" | "never" | "policy"` with `require_approval` deprecated** (design Decision 1). Every workspace would need a migration for no gain, and two keys could contradict each other during the deprecation.
- **A summary ticket like a review ticket** (design Decision 4). It would go through dispatch order, the WIP limit and expedite (ADR-0021), so the approval would wait for a ticket queue for no benefit, and it would add a ticket per waiting merge to Beads.
- **The summary as a role of an existing kind (`review`, `answer`).** Those processors are driven by a ticket, route by their own result statuses and change ticket state. A summary has none of that (Decision 4).
- **Running the summary inside `merge_or_hold`.** It would nest an agent run inside another kind's processor and lengthen the review step. A loop step keeps the run separate and crash-safe (Decision 4).
- **Re-deciding waiting units on every poll.** A config or label edit could then release a unit the human was asked to look at, without that human. Sticky "human" decisions plus a new decision per new tip avoid it (Decision 3).
- **Reading flaky gates from `history` text.** It is display text. A counter written next to it is exact (Decision 2).
- **`PurePosixPath.match` for `paths`.** It matches relative patterns from the right, so `docs/*.md` would also match `x/docs/a.md`. `fnmatchcase` on the full path is predictable (Decision 2).
- **Ignoring invalid `require_approval` values** (truthiness as today). `"policy"` would silently mean `true` on an older version and a typo like `"polcy"` would mean `true` forever. Rejecting them is a small breaking change with a clear message (Decision 1).

## Consequences and risks

- **Fixed weights misjudge some changes.** Every decision shows its contributions, so a misjudgement is visible. The threshold is configurable, and weights can become configurable later.
- **The score can be gamed by diff shape.** Splitting a change into small tickets lowers per-ticket diff points. Changes with integration branches are scored as a whole, and the rules (labels, paths, contract dirs) do not depend on size.
- **Summary cost:** one agent run per waiting unit and tip, only under `"policy"`, only for "human" decisions, bounded by `max_sendbacks + 1` per unit.
- **The summary could mislead the human.** It is labelled agent-written everywhere, never used for the decision, cleaned of terminal escapes, cut at 4000 characters, and shown next to the rules and the score.
- **Switching `true` → `"policy"`** lets `_merge_pending_ready` decide units that wait without a decision. Those the policy clears merge automatically at the next poll (Migration).
- **Sticky decisions:** raising the threshold does not release units already waiting. The human approves them.
- **A broken repo** (missing branch, failing `bd`) holds every policy merge with `inputs-unavailable`. That is visible in `orch status` and notified once per tip and error.
- **BREAKING (behaviour)** only for `require_approval` values other than bools and `"policy"`.
- **No new runtime dependency** (ADR-0004): `dataclasses`, `datetime`, `fnmatch`, `hashlib`, `json`, `pathlib`, `typing`.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **Decision integrity:** only labels, git statistics and orch counters (Decision 8). Policy labels are guarded during agent runs. Residual risk: an agent with `bd` access can still edit labels of *other* tickets in its database during its run, for example a sibling ticket of the same change. This is recorded for the threat model.
  - **Subprocesses:** git and `bd` are called with fixed argument lists, and refs come from orch state and `orch.toml`. Revisions are passed as commit ids read by `rev-parse`, so no ref text reaches `git diff` as an option. The comment body is an argument and never starts with `-`.
  - **Untrusted output shown to a human:** the summary (cleaned, cut, labelled). It is never executed, never an argument except the `bd comments add` body, and never fed back into a decision.
  - **Untrusted input to an agent:** the diff and titles in the summary prompt come from agent-written code and tickets, as for a reviewer. The summary role's tool is read-only, and it runs in a throwaway clone whose refs are separate from the repository's (Decision 4, step 2).
  - **Merges:** `orch approve` and `do_merge`/`merge_into` are unchanged (ADR-0019). The policy can only delay a merge or let one through that `false` would also let through.

## Implementation guidance

Work packages map to `openspec/changes/approval-policy/tasks.md` (2.1–5.2).

These tickets are `security-sensitive`:

- 3.2: git subprocesses, the diff parser;
- 3.3: the merge decision in both merge paths, plus the guarded labels in `agents`;
- 4.1: an agent run, result parsing, the Beads comment;
- 5.1: shows agent text.

2.1, 3.1 (pure code) and 5.2 (docs) are not.

| File | Change (task) |
|---|---|
| `src/beads_orch/config.py` | `APPROVAL_DEFAULTS`; `_check_approval(repos)` with the messages of Decision 1; `_check_summary_role(roles)` (Decision 4); both called in `Config.load` (2.1) |
| `src/beads_orch/approval.py` (new) | Decision 2's API, constants `RULES`, `FACTORS`, `MANIFESTS`, `TEST_DIRS`, `TEST_FILES`, `CODE_SUFFIXES`, `WEIGHTS` (the table as a dict), `SUMMARY_MAX = 4000`, `GIT_TIMEOUT = 60`; pure `decide`, `decision_text`, `clean` and the path classifiers `_in_dir`, `_is_manifest`, `_is_test`, `_is_code` (3.1); `inputs`, `_numstat(text) -> tuple[FileStat, ...]` (3.2); `evaluate`, `needs_human_approval`, `stored`, `fingerprint` (3.3) |
| `src/beads_orch/beads.py` | `all_issues(db)` (3.2); `comment_add(db, tid, text)` (4.1) |
| `src/beads_orch/gitops.py` | `merge_unit`, `hold_for_approval`; `merge_or_hold` as in Decision 3; `_record_flaky` increments `flaky_gates` (3.3); `summary_worktree(db, unit, tip)`, a throwaway `git clone --shared` with copied branch refs (4, step 2); the `merged automatically` line after `_merge_change` is logged by `merge_or_hold`/`_merge_pending_ready`, not inside `_merge_change` (3.3) |
| `src/beads_orch/state.py` | none: `flaky_gates` is created by `_record_flaky` with `setdefault`; the `tstate` defaults stay unchanged |
| `src/beads_orch/loop.py` | `_merge_pending_ready` as in Decision 3 (3.3); `_summarize_waiting(s, stop)` and its call (4.1) |
| `src/beads_orch/kinds.py` | `@kind("summary")` guard; `summarize(db, tid, s)` (4.1) |
| `src/beads_orch/agents.py` | `guarded_state` takes `db` and adds the policy labels (Decision 8). Callers pass it (3.3) |
| `src/beads_orch/prompts/summary.md` (new) | Decision 4 (4.1) |
| `src/beads_orch/cli.py` | `_inflight_lines` score lines, `cmd_pending` blocks (5.1) |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | the `require_approval` comment names `"policy"`; a commented `[repos.<db>.approval]` example with the defaults; `[roles.summary]` with `tool = "claude-opus-readonly"` (`orch-workspace.toml` gets that tool too if missing) (2.1, 4.1) |
| `tests/fakes/agent` | a branch for the first line containing `**change summarizer**`: writes `{"status": "done", "summary": "Changed …\nRisk: …\n…"}`; with `FAKE_SUMMARY_FAIL=1` writes no result; with `FAKE_SUMMARY_LONG=1` writes 5000 characters with an ESC character (4.1) |
| `tests/fakes/bd`, `tests/fakes/bd-go/main.go` (+ rebuilt `tests/fakes/bin/*`, `SOURCE.sha256`, ADR-0005) | `comments add <id> <text>` appends to the issue's `comments` list (shown by `show --json`); `list --all` includes closed issues (check; add if missing) (3.2, 4.1) |
| `docs/extending.md` | approval modes, the table and its validation, rules, the weights table, `[roles.summary]`, the six placeholders, read-only tools (5.2) |
| `docs/architecture.md` | step 6 "Approval" and the merge-step prose, State rows for `approval`, `approval_summary` and `flaky_gates`, the dependency line, the security-model lines (5.2; the module row is added by this ticket) |
| `README.md`, `changelog.d/+approval-policy.added.md`, `changelog.d/+approval-policy.changed.md` (the stricter `require_approval`) | 5.2 (`changed` with 2.1) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_config_approval.py` | bools and a missing key unchanged; `"policy"` without a table gives the defaults; `"sometimes"`, `1`, `"yes"`, a negative `threshold`, a `bool` threshold, a non-list `labels`, `max_diff_lines = 0`, an unknown key, `paths = ["/etc/*"]`, an absolute `adr_dir` under `"policy"` each raise `ConfigError` naming the key; a table with `true` is validated; `[roles.summary]` with `kind = "work"` and `[roles.x]` with `kind = "summary"` rejected |
| unit | `tests/unit/test_approval_decide.py` | each rule and each weight; caps at 30/15/20; `diff-size` rounding (24 → 0, 25 → 1, 750 → 30); binary files 0 lines but path rules apply; `paths` `*` crosses `/`; manifest, test and code classification; contributions order; determinism; the scenarios "Security-sensitive ticket", "Small docs change", "Rework raises the score"; `decision_text` formats; `clean` on ESC, CR, tab |
| unit | `tests/unit/test_approval_numstat.py` | `-z` records with tabs and newlines in paths, binary `-\t-`, a malformed record raises `InputsError` |
| integration | `tests/integration/test_approval_inputs.py` | temporary repos: paths and line counts for a ticket branch and for an integration branch with several tickets; `base...branch` excludes base commits merged into the branch; a missing branch gives `InputsError`; `evaluate` fails closed to `inputs-unavailable` and stores once per tip |
| integration | `tests/integration/test_approval_show.py` | prepared state: `orch status` shows `score 55/40`, the rule and the top contributors for the scenario "Waiting ticket"; `orch pending` shows the agent-written block, `Summary not written yet.` and `No summary available (…).` |
| e2e | `tests/e2e/test_approval_policy.py` | fixture workspace with `"policy"`: a low-score ticket merges and the log has `merged automatically, score`; a `security-sensitive` ticket waits; a change whose epic decides "human" waits for `orch approve <epic>` and one with a low score merges with the log line; `true` and `false` behave as before; a waiting unit is not merged by later polls after the threshold is raised in `orch.toml`; an agent run that removes `security-sensitive` from its ticket gets it restored; `orch run` with `require_approval = "sometimes"` exits 2 before any `bd` write |
| e2e | `tests/e2e/test_approval_summary.py` | a waiting merge runs the summary once (one journal line with role `summary`) and `orch pending` shows it, and the Beads comment exists; a second poll runs nothing; `FAKE_SUMMARY_FAIL` leaves the merge waiting with `No summary available`; without `[roles.summary]` no run happens; a 5000-character summary is cut with the note and its ESC shown as `?` |

**Error paths:**

- Config: `ConfigError`, exit 2 at start; a reload keeps the old config.
- Inputs: `InputsError`, which fails closed to a "human" decision with `inputs-unavailable:<reason>`, logged and notified once per tip and reason.
- Summary: every failure is a `failed`/`skipped` state with a reason. The unit keeps waiting, and the loop never stops because of it (`Exception` from the run is caught in `summarize`).
- Comment: a failed `bd comments add` is logged, and the state copy is kept.

## Migration

1. **Workspaces with `true` or `false`:** nothing changes. They get no summary runs, no new lines and no new notifications.
2. **Values other than bools** (`1`, `"yes"`, `0`, …): replace them with `true` or `false`. The config no longer loads otherwise (exit 2, the message names `require_approval`).
3. **Opting in:** set `require_approval = "policy"` for a repo, optionally add `[repos.<db>.approval]`, and set `adr_dir`, `security_dir` and `schemas_dir` if they are not set, since an empty value is no rule. For summaries, add `[roles.summary]` with a read-only tool and run `orch prompts --copy summary.md` only if the prompt is to be customised. Tickets already waiting with `ready-to-merge` from mode `true` are decided by the policy at the next poll, and those it clears merge automatically. To keep them waiting, approve or handle them before switching.
4. **Prompt overrides:** a workspace `prompts_dir` without `summary.md` uses the bundled one.
5. **Plugins:** no change. The `summary` kind and the role name `summary` are reserved.
6. **This repo** stays at `require_approval = false` until the user decides (2026-10-17).
7. **Rollback:** set `true` or `false` again. Older versions ignore the state fields `approval`, `approval_summary` and `flaky_gates`, but reject nothing: an older version reading `"policy"` treats it as `true` (truthy), which is the safe direction. `[roles.summary]` with `kind = "summary"` loads on older versions and is never dispatched.
8. Not BREAKING for result files. BREAKING (behaviour) for `orch.toml` only for `require_approval` values other than `true`, `false` and `"policy"`.

## Amendment 2026-10-18: sticky policy labels (REQ-131 (c)) and the decided head (REQ-130)

The threat model of the approval-policy change (`docs/security/threat-model.md`, AP7/R-87 and AP13/R-89) proposed two mitigations beyond this ADR. The human adopted both (beads-orch-aauo.2 `new_mitigations`, planned in beads-orch-aauo.4). The change is not released yet (branch `feature/approval-policy`), so this ADR is amended instead of superseded. Decisions 1–8 above stay in force except where this section adds to them. A planner cuts tickets from this section alone.

### A1. The state field `policy_labels_seen`

- **Where:** the ticket entry `s["tickets"][key(db, tid)]`, key `"policy_labels_seen"`, next to `approval`, `approval_summary` and `flaky_gates`.
- **Shape:** a sorted list of distinct `str`, e.g. `["security-sensitive"]`. Writers add only names that are in `approval.policy(db).labels` at the time of writing.
- **Meaning:** policy labels that orch has seen on this ticket in Beads, at a run snapshot or at a decision, in a `"policy"` repo. The list only grows (A4).
- **Reading** (`approval._seen(entry: object) -> frozenset[str]`): a missing entry, a non-dict entry, a value that is not a `list`, or a list with any element that is not a `str` counts as **empty** (the whole value, as for Decision 6's shape rule). A valid list is read as is. Matching against the configured labels happens in `decide`, as for Beads labels, so a name later removed from `[repos.<db>.approval] labels` stops counting, and counts again if it is configured again.
- **Older versions** ignore the key. `state.tstate` defaults are unchanged; the key is created only by `note_seen` (A2).
- **No other new contract:** no `orch.toml` key, result-file field, event, kind, prompt placeholder, command or flag.

### A2. Writers

One writer function in `approval.py`:

```python
def note_seen(s: dict, db: str, tid: str, names: Iterable[str]) -> bool:
    """Add the configured policy labels among `names` to the ticket's policy_labels_seen."""
```

- Returns `False` and touches nothing when `mode(db) != "policy"`, or when `set(names) & set(policy(db).labels)` is empty. So it never creates a ticket entry without a label to record, and repos with `true` or `false` never get the key.
- Otherwise it calls `tstate(s, db, tid)`, computes `new = sorted(_seen(entry) | wanted)`, writes `entry["policy_labels_seen"] = new` only when `new` differs from the stored value (an invalid stored value is replaced), and returns whether it wrote.
- It never raises for a valid `s`. It runs no subprocess and calls no `bd`.

It is called in two places:

1. **At the run snapshot.** `agents.run_agent` gets a new keyword-only parameter `s: dict | None = None`. Right after `snapshot = guarded_state(issue(db, tid), keep_role_labels, db)` succeeds, and when `s is not None`, it calls `approval.note_seen(s, db, tid, snapshot[2])`. `snapshot[2]` already holds the policy labels in a `"policy"` repo (Decision 8). A failed snapshot records nothing. The free continuation run reuses the same snapshot and records nothing more. Every caller in `kinds.py` passes its `s`: `process_work`, `process_review`, `process_answer`, `_process_meta` (plan, replan) and `_run_summary`. The record reaches disk with the processor's next `save_state`, which merges per ticket entry.
2. **At each decision.** `approval.inputs` keeps the rule "`inputs` never creates a ticket entry". It reads and returns what it saw (A3). `approval.evaluate` writes: after `inputs` succeeded, and before it stores or returns the decision, it calls `note_seen(s, db, t, names)` for every `(t, names)` in `inp.observed`. These are all tickets of the unit: the ticket, or for a change the epic and its tickets of Decision 5, closed ones included. This runs for automatic and human decisions. The shortcuts that return a stored human decision without calling `inputs` (`sticky=True`, or the same fingerprint) and the `InputsError` path record nothing. They already hold the unit.

Tickets of an integration change are recorded at their own run snapshots, because they merge into the integration branch without a decision (Decision 5), and again at the epic's decision.

### A3. Reader, rule text and display

`Inputs` gets two fields with defaults, so existing constructions stay valid:

```python
@dataclass(frozen=True)
class Inputs:
    ...  # tip, merge_base, labels, files, review_rounds, sendbacks, flaky as before
    seen_only: frozenset[str] = frozenset()  # seen names that no unit ticket carries in Beads now
    # (ticket, its sorted policy labels in Beads now), tickets without any omitted
    observed: tuple[tuple[str, tuple[str, ...]], ...] = ()
```

`inputs(db, unit, s)` step 3 and step 4 become:

- `beads_names`: the Beads labels as today (`bd show` for a ticket, `all_issues` rows for a change), also kept per ticket.
- `seen_names`: the union of `_seen(entry)` over the entries of `unit.tickets` that step 4 already reads.
- `labels = beads_names | seen_names` and `seen_only = seen_names - beads_names`.
- `observed`: for each id in `unit.tickets` order, `(id, tuple(sorted(<its Beads labels> & set(policy(db).labels))))`, omitting ids with an empty tuple.

`decide` stays pure. Each matched configured label is printed once, sorted by name as before:

- `label:<name>` when a unit ticket carries it in Beads now;
- `label:<name> (seen)` when it is in `inputs.seen_only`.

The rule kind is still `label` (the text before the first `:`), and `RULES` and `FACTORS` are unchanged. The `labels` factor gives 40 points once, from either source. `decision_text`, the log lines (Decision 6), `orch status`, `orch pending` and the notification (Decision 7) show the rule string unchanged, so an operator sees `rules: label:security-sensitive (seen)` and knows that the label is no longer in Beads. No display code changes; `clean` already covers the text. Example log line: `<epic>: ready to merge, waiting for approval (score 40/40; rules: label:security-sensitive (seen))`.

Decision 8 is extended by one input: **orch's own record of labels it read from Beads**. It is still no agent output: the seen list holds only configured label names that orch read from Beads, and only orch writes it.

### A4. Removal: none, the human approves

No command, flag, config key or event removes a seen label. "A human removes them through orch" is `orch approve <unit>`: Decision 3 already lets it merge a `ready-to-merge` unit whatever the stored decision says. The list is never shrunk automatically, and closed tickets keep it.

Operator-visible consequences, documented in `docs/extending.md` (A7):

- A policy label that a planner set by mistake and someone removed in Beads keeps holding every later decision of every unit that contains that ticket: the ticket after each rework (new tip), and the change epic. Each such unit waits with `label:<name> (seen)` until `orch approve`.
- Removing the name from `[repos.<db>.approval] labels` stops it counting for all tickets of the repo (a policy change, which Decision 3 re-decides by fingerprint). Configuring it again restores the old records.
- Switching a repo to `true` or `false` leaves the lists in state, unused. Switching back to `"policy"` makes them count again.
- Editing `.orchestra/state.json` by hand is not a supported way to remove a record.

### A5. Interaction with the fingerprint (Decision 3)

The seen lists are **not** part of `fingerprint`. A seen record never needs a new decision for correctness:

- An **automatic** decision is never reused. Since beads-orch-aauo.12, `evaluate` recomputes it on every call, as the docstring says ("an automatic one is always recomputed", REQ-129 (c)). A label seen after an automatic decision therefore counts at the next `merge_or_hold` or `_merge_pending_ready` pass, and the REQ-130 check (A6) stops the merge of a head that was decided before.
- A **human** decision is reused by fingerprint or `sticky`. A seen label can only add a rule, so the reused decision is not wrong. Only its rule text can lack the new `(seen)` entry until the next tip.

**Invariant for later changes:** whoever makes `evaluate` reuse an automatic decision must add a digest of the unit's seen lists (and of the Beads labels) to the fingerprint in the same change. The unit test of A8 pins today's behaviour.

A forged or corrupted `policy_labels_seen` can only add configured labels, so it can only make a decision stricter. That matches the REQ-129 (c) stance for `state.json`.

### A6. Decision 3 note: an automatic merge merges only the decided head (REQ-130)

Decision 3's `merge_or_hold` and `_merge_pending_ready` pseudo-code is extended as implemented by beads-orch-aauo.24:

- `do_merge(db, tid, s, target=None, *, decided: str | None = None)` and `_merge_change(db, tid, s, epic_issue, k, rec, decided: str | None = None)`.
- `merge_or_hold` and `loop._merge_pending_ready` pass `decided=gitops.decided_tip(s, db, tid)` when they go on to merge because a `"policy"` decision has `human is False`. `decided_tip` is the stored entry's `fingerprint["tip"]`, or `""` without a valid entry, which accepts no head (fail closed).
- With `decided` set, the accepted heads are `{decided}`, plus the merge commit that this call's own `ensure_base` (ticket) or `sync_integration` (change) created when it returned `merged`. Such a commit must have exactly two parents: the first in the accepted set, and the second reachable from `refs/heads/<base>` (`gitops._base_merge_on`). The head pinned before the merge gate must be accepted. Otherwise the call returns `(False, "<branch> moved after the approval decision; it is decided again.", "moved")` before the gate and without `merge_into`. `route_merge_failure` keeps `ready-to-merge`, and the next `_merge_pending_ready` pass decides afresh on the new head. That fresh `evaluate` is REQ-130 (a)'s third case, "a head a fresh evaluation clears". `do_merge` never calls `evaluate` itself.
- The existing pin check between the gate and `merge_into` (REQ-101, REQ-106 (d)) stays.
- `orch approve` passes nothing (`decided=None`). The human's merge is not bound, as before. `merge_into` and ADR-0019 are unchanged; ADR-0019 is not amended.

### A7. Migration and documentation

- **Workspaces with `true` or `false`:** nothing changes. `note_seen` writes nothing, `guarded_state` is unchanged (REQ-131 (b)), and no state key appears.
- **`"policy"` repos:** start with empty lists. Labels present in Beads count as before. A label counts after its removal only if orch saw it at a run snapshot or a decision after this change is deployed.
- **Rollback:** older versions ignore `policy_labels_seen`.
- Not BREAKING for `orch.toml` or result files. No template `orch.toml` key and no `tests/fakes` change: the fake agent's `FAKE_HOOK` already lets a test remove labels with the fake `bd`.
- **`docs/architecture.md`:**
  - a State row: `Seen policy labels, policy_labels_seen per ticket: sorted configured approval labels orch read from Beads at a run snapshot or a decision; they count for every later decision of a unit containing the ticket, never shrink, read only after a shape check | .orchestra/state.json; older versions ignore it`;
  - the "Approval policy" security-model line gains: "Policy labels that orch has seen on a ticket keep counting after a removal in Beads (`label:<name> (seen)`); only `orch approve` overrides them."
- **`docs/extending.md`, merge-approval section:** after the label caveat paragraph: "orch remembers the configured labels it has seen on a ticket, at each agent run and each decision. A label removed in Beads afterwards still counts and shows as `label:<name> (seen)`, for the ticket and for its change. There is no command to forget it: approve such a unit with `orch approve`, or remove the name from `labels`." The template comment of `[repos.<db>.approval]` (`templates/orch.toml`, `templates/orch-workspace.toml`) gains one line: `# labels orch has seen on a ticket keep counting after removal; orch approve overrides`.
- **Changelog:** extend `changelog.d/+approval-policy.added.md` by one sentence on sticky policy labels. No new fragment.
- The threat model (REQ-131 (c), R-87 status, the REQ mapping and the test wording `label:security-sensitive (seen)`) is updated by the security-arch ticket that follows. It is not part of the implementation ticket.

### A8. Implementation guidance

One implementation ticket, `security-sensitive` (it touches the merge decision, the guarded agent-run path and state read back into a decision), plus the docs ticket.

| File | Change |
|---|---|
| `src/beads_orch/approval.py` | `_seen(entry) -> frozenset[str]`; `note_seen(s, db, tid, names) -> bool` (A2); `Inputs.seen_only`, `Inputs.observed` and their computation in `inputs` (A3); `decide` prints `label:<name> (seen)` (A3); `evaluate` calls `note_seen` for `inp.observed` after `inputs` succeeds (A2). imports `Iterable` from `collections.abc` |
| `src/beads_orch/agents.py` | `run_agent(..., s: dict \| None = None)`; `note_seen` after the snapshot (A2) |
| `src/beads_orch/kinds.py` | the five `run_agent` calls pass `s=s` |
| `docs/architecture.md`, `docs/extending.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+approval-policy.added.md` | A7 (docs ticket; may be the same ticket if the planner prefers) |

**Proving tests:**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_approval_seen.py` (new) | `_seen` gives empty for `None`, a non-dict, `"x"`, `["a", 1]`, and the set for `["a", "b"]`; `note_seen` in mode `false`/`true` writes nothing and creates no entry; in `"policy"` it writes only configured names, sorted, as a union with the old list, never removes, replaces an invalid value, creates no entry for unconfigured names only, and returns whether it wrote |
| unit | `tests/unit/test_approval_decide.py` | `Inputs(labels={"security-sensitive"}, seen_only={"security-sensitive"}, …)` gives the rule `label:security-sensitive (seen)` and `labels` 40; a name in both Beads and the seen list prints `label:<name>`; an unconfigured seen name matches nothing; `RULES`/`FACTORS` unchanged |
| integration | `tests/integration/test_approval_inputs.py` | `evaluate` on a ticket carrying `security-sensitive` writes `policy_labels_seen == ["security-sensitive"]`; after the label is removed in the fake `bd` and a new commit lands on the branch, `evaluate` decides human with `label:security-sensitive (seen)`; a clean change decision writes no key and creates no entry for its tickets; with a stored automatic decision and an unchanged tip, a seen list added afterwards makes the next `evaluate` human (A5 invariant) |
| e2e | `tests/e2e/test_req_approval_policy.py` (`test_req131_c_…`) | `"policy"` repo, a change with members A (`security-sensitive`, higher priority, so it runs first) and B whose `FAKE_HOOK` runs `bd label remove A security-sensitive`: the label is gone from A in Beads, the epic's stored decision has `label:security-sensitive (seen)`, the epic waits with `ready-to-merge`, and `orch approve <epic>` merges it; the same flow with `require_approval = false` merges and no ticket entry has `policy_labels_seen` |

TEST line for the implementation ticket: `python -m pytest -q tests/unit/test_approval_seen.py tests/unit/test_approval_decide.py tests/integration/test_approval_inputs.py tests/e2e/test_req_approval_policy.py`. The docs ticket has no `TEST:` line.

**Error paths:** `note_seen` cannot fail for a valid state dict. A failed snapshot or an `InputsError` records nothing (the unit is held anyway in the second case). An invalid stored value reads as empty and is overwritten by the next write.

**Residual risk (for the threat model):** a policy label removed before orch first sees it is never recorded. This covers a label that the planner never set, and a label removed from a ticket that has not run and is not part of a decided unit yet. R-87's planner case remains, as the threat model expects. `paths` stays the control for code that must always be seen (REQ-131 (d)).
