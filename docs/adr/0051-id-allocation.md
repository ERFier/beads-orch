# ADR-0051: Id allocation — agents reserve sequential ids across every local branch

Status: Accepted · Date: 2026-10-27 · Candidate beads-orch-zavs · Spec openspec/changes/id-allocation · Builds on ADR-0046 (parallel dispatch), ADR-0019 (integration branches), ADR-0044 (ids are never reused) · Amended by ADR-0055 (Decisions 2 and 3)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0055](0055-id-scan-examples.md) (D2, D3): count up to first gap >100 with reservations; prune against base's counted top. Edited in place: beads-orch-xz53: D2 scan regex and implementation regex changed to allow ids after a CSI sequence.

## Context

- **Parallel branches take the same sequential ids.** Seen on 2026-10-25 at 23:45, the first live base conflict after ADR-0038:
  - `develop` (question-triage follow-up `beads-orch-aij0`) and `feature/change-ticket-tree` both added the threat-model risks `R-164` and `R-165`;
  - `beads-orch-12f6` picked ADR-0041, which `feature/change-ticket-tree` had already taken;
  - the merge-resolve agent (`beads-orch-jnlm.16`) renumbered the branch's `R-164..R-168` to `R-169..R-173`. That took 27 min from conflict to resolution, and a review approved it.

  Every agent picks "the next free number" from the files of its own branch: the architect prompt says "following the existing numbering", the system architect prompt says "next free number", and this repo's proposals say "the next free ids are REQ-… unless a change merged in between takes them". A branch does not see the ids on other open branches. With `max_parallel > 1` (ADR-0046), two branches that both add an ADR, a `REQ-`, `R-`, DFD or STRIDE row id pick the same number. The same happens between a change's integration branch (ADR-0019) and a ticket on the base.
- **The ids are spread over many branches.** On 2026-10-27 this repo has 66 local branches. One `git grep -o -w` for `REQ-` over all of them, limited to `docs/adr`, `docs/security` and `docs/decisions.md`, took 0.4 s wall and found 287 distinct ids, the highest `REQ-287`. The same grep over `openspec/changes` also finds `REQ-999`, an example id in an archived spec, so a scan must be limited to the configured decision and security paths.
- **How many conflicts this avoids is not measured.** The observed case cost one resolution ticket and 27 min. The Workflow follow-up (Migration) counts id collisions in resolution tickets before and after.

This ADR takes the candidate `beads-orch-zavs`.

Code facts the decisions rely on:

- **Where ids are chosen.** `architect.md` says the ADR follows "the existing numbering" and `system-architect.md` says "next free number"; the security-architect prompts write `REQ-*`, `SREQ-*`, risk ids (`R-`) and STRIDE rows; in this repo, proposals name the expected numbers and the change's first task writes the ADR, the index lines and the threat-model rows on the integration branch. No source sees other branches.
- **Paths.** Each repo configures `adr_dir`, `security_dir` and `decisions_file` (`agents.render` passes them as `$ADR_DIR`, `$SECURITY_DIR` and `$DECISIONS`). In this repo, the 66 local branches hold ids only in those paths, except for example ids in archived OpenSpec specs.
- **Branches.** Ticket branches, `feature/<change>` integration branches, `docs/` proposal branches, `chore/release-*` branches and the base are all local heads (`refs/heads/*`). orch never pushes, so every open branch orch knows is local.
- **orch-agent.** `agentcli.main` serves `ask`, `backlog` and `result` (`SUBCOMMANDS`) and knows its run from `ORCH_AGENT_CONFIG`, `ORCH_DB` and `ORCH_TICKET`. `ask` already writes orch's local state under the state lock (`set_notify_deferred`, `q_save`). The agent-confinement spec lists the subcommands.
- **State.** `state.json` sections named in `state._DICT_SECTIONS` are merged per entry by `save_state`, so an entry another process adds survives a save of the dispatcher's copy. `state_lock()` holds `state.lock` (10 s timeout, `TimeoutError`; a lock older than 30 s is stolen), so nothing slow may run inside it.
- **Index guard.** `tests/unit/test_req_index.py` checks that every `test_req<n>` resolves to a row or index line. It does not need consecutive ids. ADR-0044 forbids reusing or renumbering an id.

Goals: two branches never get the same new id from the command; the agents that write ids use the command; the planned ids of a proposal stay reserved until the change writes them.

Non-goals: keep-both conflicts at the end of a table or file; renumbering existing collisions; enforcing the command; several orch processes on one workspace.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The four ADDED requirements of `openspec/changes/id-allocation/specs/id-allocation/spec.md` get ids in spec order and class `spec` in the threat model's Requirement index (no REQ rows); tests are named `test_req288_…`, `test_req289_…`, `test_req290_…` and `test_req291_…`. ADR-0051 and REQ-288..REQ-291 were free on every local branch on 2026-10-27 (develop `b4b9354`; `git grep -ohwE 'ADR-0[0-9]{3}|REQ-[0-9]+' $(git for-each-ref --format='%(refname)' refs/heads/) -- docs/adr docs/security docs/decisions.md` gives at most ADR-0050 and REQ-287); later tickets read them from here. The MODIFIED agent-confinement requirement ("Agents call back through orch-agent") has no REQ id and gets none.

| ID | Requirement | Capability |
|---|---|---|
| REQ-288 | Ids are reserved across every local branch | `id-allocation` |
| REQ-289 | A reservation holds until the base branch passes it | `id-allocation` |
| REQ-290 | A reservation request is checked before anything is read | `id-allocation` |
| REQ-291 | Prompts reserve ids before they write them | `id-allocation` |

## Decision

### 1. The agent reserves ids with a command when it needs them (REQ-288; agent-confinement MODIFIED)

- `orch-agent ids <prefix> [--count <n>]` runs inside agent runs. The owner is `ORCH_TICKET`, the repo is `ORCH_DB`.
- `orch ids <prefix> [--count <n>] [--repo <db>]` is for humans. The owner is `human`; `--repo` is needed when the workspace has more than one repo, and defaults to the only repo otherwise.
- Both print `n` new ids (`--count`, 1–20, default 1), one per line, and exit 0. Both go through `cli.cmd_ids`, as `ask` and `backlog` share `cli.cmd_ask` and `cli.cmd_backlog`.
- `agentcli.SUBCOMMANDS` becomes `("ask", "backlog", "ids", "result")`. This widens the agent-confinement requirement "Agents call back through orch-agent": `orch-agent` offers `ask`, `backlog`, `ids` and `result` and no others, and `ids` has the same effect as `orch ids --repo <db>` with the run's ticket as owner.

Example: `orch-agent ids REQ- --count 3` prints `REQ-288`, `REQ-289` and `REQ-290`.

Rejected:

- **orch reserves ids itself at plan time or dispatch.** orch cannot know which families, or how many ids, a ticket or proposal will need. A fixed block per ticket leaves gaps for every ticket that writes none.
- **A prompt placeholder with the highest ids in use.** Two runs started at the same time read the same numbers. This is the collision the change removes.
- **A counter in Beads.** Every reservation would be a `bd` write (about 4 s each after the export change of 2026-10-25), and concurrent `bd` writes from agents are the open risk named in `beads-orch-dxl`.

### 2. The scan covers every local branch, in the configured paths only (REQ-288)

- **Paths.** The repo's non-empty `adr_dir`, `security_dir` and `decisions_file` (from `C.repos[db]`). With none of them configured, the command fails (Decision 4).
- **Refs.** Every `refs/heads/*`, listed with `git for-each-ref --format=%(refname) refs/heads/`.
- **Ids.** One call `git grep -o -E -e '<CSI>?[A-Za-z0-9_]*<prefix>[0-9]+[A-Za-z0-9_]*' <every ref> -- <paths>` (argument list, run in `gitops.ref_dir(db)`) gives `ref:path:match` lines. The parser accepts only a full match of optional CSI followed by `<prefix><digits>`, preserving git's ASCII word boundaries while allowing an id immediately after a CSI sequence. Only numbers of 1–6 digits count; a longer number is ignored. *(Amended by beads-orch-xz53.)*
- **ADR file names.** For the prefix `ADR-` only, one more call `git grep -l -e '' <every ref> -- <adr_dir>` lists the files; the leading digits of each file name (1–6 digits, e.g. `0007` of `0007-x.md`) count as ADR numbers, so an ADR whose text never names `ADR-NNNN` still counts.
- **Exit status.** `git grep` exit 1 means "no match" (nothing found). Any other non-zero status of `git grep` or `git for-each-ref` is an error (Decision 4), never "no id".
- **Outside the lock.** The scan runs before the state lock is taken. A new id written in the meantime came either from a reservation, which is checked under the lock (Decision 3), or from outside the command, which is out of scope.

Rejected:

- **The base branch only.** It misses the observed case: both ids were on open branches.
- **Only `feature/*` and integration branches.** Ticket branches on the base, `docs/` proposal branches and release branches also add ids.
- **The whole tree.** Example ids (`REQ-999` in an archived spec) and code constants would raise the numbers.
- **The run's uncommitted worktree.** A retry finds its own ids in its reservations and on its branch. Reading another run's worktree would cross confinement.

### 3. Reservations live in `state.json` until the base branch passes them (REQ-289)

- **Section.** A new top-level dict section `ids`, with entries `ids["<db>:<prefix><n>"] = {"ticket": <tid or "human">, "at": <ISO time>}`, where `<n>` is written as printed (with its padding). `ids` joins `_DICT_SECTIONS`, so `save_state` merges it per entry and the dispatcher's next save keeps entries another process added.
- **One hold.** Under one `state_lock()` hold, the command reads the `ids` section from disk, prunes, chooses, records the printed ids and writes the file.
- **Pruning.** In that hold, the command drops the reservations of that repo and prefix whose number is at most the highest number of the prefix on the base branch (`config.base_of(db)`, taken from the scan of Decision 2; for `ADR-` including the file names).
- **Choosing.** The next number is one more than the highest of the scan result over all refs and every remaining reservation of the same repo and prefix; the `n` printed ids are that number and the `n − 1` after it.
- **Malformed entries.** A key that does not parse as `<db>:<prefix><n>` is ignored when choosing and is left in place (never pruned). A key that parses but whose value is not an object still counts as a reservation, so a damaged file never lowers a number.

A proposal's planned ids live only in `openspec/changes/<name>/` text, which the scan does not read. The reservation therefore has to outlive the proposal ticket until the change writes the ids into the configured paths and merges into the base. That is why pruning keys on the base and not on the ticket.

Rejected:

- **Release a reservation when its ticket closes.** That loses a proposal's ids before the change writes them.
- **A separate file with its own lock.** That is a second lock protocol, while `state.json` already has per-entry merge and the lock.
- **A time limit on reservations.** A change can stay open for days. An unused reservation costs only a gap.

### 4. Input checks and errors (REQ-290)

Checked in this order; every error reserves nothing:

1. `<prefix>` must match `[A-Z]{1,8}-?` (full match). `--count` must be an integer from 1 to 20. Anything else exits 2 with `orch-agent ids: <reason>` (`orch ids: <reason>` for the human command), naming the prefix or the count, before git or the state is touched.
2. For `orch ids`, an unknown `--repo` is rejected the same way (exit 2), and so is a missing `--repo` in a workspace with more than one repo.
3. `orch-agent ids` outside a run (no `ORCH_AGENT_CONFIG`) exits 2 with the existing `agentcli.OUTSIDE_RUN` text, as the other subcommands do.
4. A repo without `adr_dir`, `security_dir` and `decisions_file` exits 2 with `repo <db> configures no adr_dir, security_dir or decisions_file`.
5. A failed `git grep` (other than exit 1, "no match") or `git for-each-ref` exits 1 with `ids: cannot read the branches of <db>: <cleaned one-line stderr>` (stderr through `one_line(clean(...))`).
6. A lock timeout exits 1 with the `TimeoutError` text (`Could not acquire <path> within 10 s`).

Branch text is never printed or logged; only the parsed integers are used.

### 5. Output format (REQ-288)

- Each stdout line is `<prefix><n>`; nothing else is printed on stdout.
- If the highest number found (scan or reservation) was written with leading zeros (`0050`), `n` is zero-padded to that width (`0051`). Otherwise `n` is unpadded (`287` → `288`).
- With nothing found, numbering starts at `1`, except for `ADR-`, which starts at `0001` (the `NNNN` of the architect prompt).
- The `orch ids` help and `docs/extending.md` show `ADR-`, `REQ-` and `R-` as examples.

Rejected:

- **A configured width per prefix.** That needs a new `orch.toml` key for a rule the files already show.

### 6. The prompts reserve, the planner copies (REQ-291)

The rule goes into these bundled prompts, as one paragraph next to the existing `$ORCH` instructions:

- `proposer.md`, `architect.md`, `security-architect.md`, `system-architect.md`, `system-security-architect.md`, `worker.md`: a new ADR number, `REQ-`/`SREQ-`, risk, DFD or STRIDE row id in `$ADR_DIR`, `$SECURITY_DIR` or `$DECISIONS` comes from `$ORCH ids <prefix> --count <n>`, and the agent writes exactly the printed ids. Ids the ticket or change already names stay as they are.
- `merge-resolver.md`: when both sides use the same id, reserve new ids for the side being merged in and renumber only that side.
- `openspec-input.md`: the ids a change names are reserved; copy them into the tickets verbatim and never choose new ones.

First lines and the spec-input headings stay unchanged, so the fake agent and `test_req25_b_*` still recognise every role; `tests/fakes/` does not change. The planner itself writes no ids into the configured paths, so `planner.md` is unchanged. The tester and reviewer prompts do not number anything.

Rejected:

- **Leave the rule to each workspace's own prompts.** Every workspace with parallel dispatch has the problem.
- **Have the reviewer reject ids that were not reserved.** That is enforcement, a non-goal. Reviews stay about the diff.

### 7. State and compatibility

- `ids` is a new top-level dict section of `state.json`. A file without it loads as `{}`. An older orch reading a newer file treats `ids` as an unknown top-level key, keeps it, and merges it as a scalar.
- No `orch.toml` key, result-file field, journal field, hook event, kind, label, prompt placeholder, module or dependency is added. New are only the `orch-agent` subcommand `ids`, the `orch` subcommand `ids` and the `state.json` section `ids`.
- The new `orch-agent` subcommand widens the agent-confinement requirement (MODIFIED, Decision 1). The `orch` subcommand gets help and completion through the existing parser rules (cli-help).
- Not BREAKING for `orch.toml`, `state.json`, result files or the journal.

## Invariants

- **No push, tags only created, branch moves only through `merge_into`:** untouched. The command runs only `git for-each-ref` and `git grep` and creates or moves no ref.
- **No `shell=True`:** git runs with argument lists through `util.git`. The prefix reaches git only after the check of Decision 4, as a `-e` pattern.
- **Agent output is untrusted:** the prefix and count are checked, and branch content yields only bounded integers (1–6 digits). No text from a branch is printed, logged or passed on.
- **Hooks never stop the loop:** untouched. No event is added.
- **State lock:** held only for the read, prune, choose and write of the `ids` section, never during the scan.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **Gaps.** A reserved id that is never used stays a gap, as do ids a malicious or confused agent reserves in bulk. | At most 20 per call. The index guard allows gaps; ADR-0044 forbids reuse, not gaps. |
| **Inflation by branch content.** An agent can write `REQ-999999` on its branch to raise the next number for everyone. | Numbers of seven or more digits are ignored. Within that bound, the cost is gaps only. |
| **Ids written without the command.** A human or an older custom prompt still collides as today. | The scan of every branch makes their ids visible to the next reservation. |
| **Keep-both conflicts remain.** Two changes appending index lines or decision lines at the same place still conflict. | Distinct ids make the resolution mechanical. Whether that is cheaper than today is measured in the Workflow follow-up. |
| **Old open proposals.** A proposal written before this change names ids it did not reserve; the scan does not read `openspec/changes`, so another branch can take them first. | The first task of such a change re-reserves (Migration). |
| **Requirement id overlap with a parallel change** before the command exists. | ADR-0051 and REQ-288..REQ-291 were checked free on every local branch by hand (Requirement numbers); later tickets read them from here. |

Security (the "Id-allocation assessment (ADR-0051)" section of the threat model is the next ticket of this change, owned by the security architect; this ADR adds only the four `spec` lines to the Requirement index, and no `security` REQ is derived here, ADR-0044 Decision 5):

- **New flow:** `orch-agent ids` → `state.json` (`ids` section). The input is the agent's prefix and count after the checks of Decision 4; the output is ids built from orch's own arithmetic. This is the same crossing as `orch-agent ask` writing the question file and the state. A forged entry in `ids` can only raise numbers (gaps), the R-35/R-120 class, rated L1 × I1, Accepted (band).
- **New read:** branch content of every local head, in the configured paths. Only `\d{1,6}` after a checked prefix is used. Nothing is echoed, and the error text is git's stderr through `one_line(clean(...))`.
- No secret, network or Beads write is involved. No new `security` REQ is expected unless the assessment finds a crossing this section misses.

Other consequences:

- Contract surface: new commands `orch-agent ids <prefix> [--count <n>]` and `orch ids <prefix> [--count <n>] [--repo <db>]`, the `state.json` section `ids`, and the outputs `orch-agent ids: <reason>`, `repo <db> configures no adr_dir, security_dir or decisions_file` and `ids: cannot read the branches of <db>: <stderr>`.
- **No** new `orch.toml` key, result-file field, journal field, hook event, kind, label, prompt placeholder, module or dependency.
- Not BREAKING for `orch.toml`, `state.json`, result files or the journal.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged; no new e2e test: every behaviour is one command over temporary git repos (integration), or arithmetic and prompt text (unit).
- One `added` changelog fragment for the change (`changelog.d/+id-allocation.added.md`).

## Implementation guidance

### `src/beads_orch/gitops.py`

`IdNumber` is defined in `state.py` (below), because `gitops` imports `state` and not the other way round; `gitops` imports it from there.

```python
def id_scan(db: str, prefix: str) -> tuple[dict[str, IdNumber], IdNumber | None]:
    """Decision 2: the highest number of `prefix` per ref in the configured paths.

    Returns (per-ref maxima keyed by full ref name, highest over all refs).
    Raises RuntimeError("ids: cannot read the branches of <db>: <stderr>") on a git failure
    other than `git grep` exit 1, ValueError("repo <db> configures no adr_dir, security_dir
    or decisions_file") when no path is configured.
    """
```

- Paths: `[p for p in (r.get("adr_dir"), r.get("security_dir"), r.get("decisions_file")) if p]` with `r = C.repos[db]`.
- Refs: `git("for-each-ref", "--format=%(refname)", "refs/heads/", cwd=ref_dir(db), check=False)`.
- Ids: `git("grep", "-o", "-E", "-e", f"(\x1b\\[[0-?]*[ -/]*[@-~])?[A-Za-z0-9_]*{prefix}[0-9]+[A-Za-z0-9_]*", *refs, "--", *paths, cwd=ref_dir(db), check=False)`; parse the part after `ref:path:` with a full match of optional CSI followed by `<prefix>(\d+)`, then keep `re.fullmatch(r"\d{1,6}", digits)`. *(Amended by beads-orch-xz53.)*
- ADR file names (prefix `ADR-` only): `git("grep", "-l", "-e", "", *refs, "--", adr_dir, ...)`; take `re.match(r"(\d{1,6})(?!\d)", basename)`.
- A ref list too long for one argument list is not expected (66 refs today); no chunking.

### `src/beads_orch/state.py`

```python
_DICT_SECTIONS = (..., "runs", "ids")


@dataclass(frozen=True)
class IdNumber:
    value: int  # the parsed number, 1–6 digits
    width: int  # len of the digit string as written ("0050" -> 4)


ID_PREFIX_RE = re.compile(r"[A-Z]{1,8}-?")


def reserve_ids(
    db: str,
    prefix: str,
    count: int,
    owner: str,
    found: IdNumber | None,
    base_found: IdNumber | None,
    now: str,
) -> list[str]:
    """Decision 3 in one state_lock() hold: read `ids` from disk, prune entries of (db, prefix)
    at or below base_found, choose above max(found, live reservations), record, write.
    Returns the printed ids (Decision 5 padding). Raises TimeoutError on a lock timeout."""
```

- Key parsing: `f"{db}:"` prefix, then `prefix`, then `\d{1,6}` to the end; anything else is malformed (ignored, kept).
- Padding: the width of the highest `IdNumber` among scan and reservations when it has a leading zero; nothing found → start at 1, width 4 for `ADR-`, else 1.

### `src/beads_orch/cli.py`

```python
def cmd_ids(a: argparse.Namespace) -> None:
    """Decision 4 checks, then gitops.id_scan, then state.reserve_ids; prints one id per line.
    Reads a.prefix, a.count, a.repo (None for orch-agent: ORCH_DB) and a.owner."""
```

- Parser `ids` with `prefix`, `--count` (default 1) and `--repo`; help names `ADR-`, `REQ-`, `R-` as examples. Validation of the prefix and count is in `cmd_ids` (not `type=`), so both commands give the same `<cmd> ids: <reason>` text with exit 2.
- `ValueError` → exit 2; `RuntimeError`, `TimeoutError` → exit 1 with the message on stderr.

### `src/beads_orch/agentcli.py`

- `SUBCOMMANDS = ("ask", "backlog", "ids", "result")`; the parser takes `prefix` and `--count`; `main` loads the config from `ORCH_AGENT_CONFIG` and calls `cli.cmd_ids` with `repo = ORCH_DB` and `owner = ORCH_TICKET`. No stdin is read for `ids`.

### Prompts (`src/beads_orch/prompts/`)

The paragraphs of Decision 6 in `proposer.md`, `architect.md`, `security-architect.md`, `system-architect.md`, `system-security-architect.md`, `worker.md`, `merge-resolver.md` and `openspec-input.md`; first lines and spec-input headings unchanged.

### Tests (offline; `tests/fakes/` unchanged)

- REQ-288: integration, `tests/integration/test_ids.py` (`test_req288_…` "Id on another branch", "ADR padding and file names", "Ids outside the configured paths", "Concurrent calls"); unit, `tests/unit/test_ids.py` (next number, padding).
- REQ-289: integration, `tests/integration/test_ids.py` ("Proposal ids stay reserved", "Pruned after the merge"); unit, `tests/unit/test_ids.py` (pruning, malformed key kept, "Dispatcher save keeps reservations").
- REQ-290: unit, `tests/unit/test_ids.py` (bad prefixes `req-`, `REQ-;x`, `ABCDEFGHI`, empty; counts 0, 21, `x`; "Inflated number on a branch"); integration, `tests/integration/test_ids.py` ("Repo without id paths", "Unreadable branches", several repos without `--repo`).
- REQ-291: unit, `tests/unit/test_req_prompt_rules.py`; `test_req25_b_*` unchanged.
- agent-confinement: integration, `tests/integration/test_agentcli.py` ("Agent reserves ids", `test_unknown_subcommand` lists `ids`, `test_outside_run_has_no_effects` gains an `ids` case).

### Docs

`docs/extending.md` (the command, prefix rule, count, paths scanned, reservations and pruning, padding, and the prompt rule for workspaces with their own prompts), `docs/architecture.md` (the `ids` state section and the agent callback list), `openspec/config.yaml` (this repo's rule), the "Id-allocation assessment (ADR-0051)" of `docs/security/threat-model.md` (security architect), `changelog.d/+id-allocation.added.md`.

## Migration

- Workspaces: nothing to do. No `orch.toml` key; the command uses the existing `adr_dir`, `security_dir` and `decisions_file`.
- Workspaces with their own prompts add the reserve rule of Decision 6 to the prompts that write ids; without it, their agents collide as today.
- Existing `state.json` files load unchanged (`ids` absent → `{}`). Rollback: an older orch keeps `ids` as an unknown key and ignores it.
- Old open proposals that name ids they did not reserve: the first task of such a change re-reserves the ids it names with `orch-agent ids` (or `orch ids`) and uses the printed ones if they differ.
- This repo's Workflow follow-up (`openspec/changes/id-allocation/tasks.md`):
  - after archive, close `beads-orch-zavs` with a reason naming the change, unless `close-candidates` already closed it through the `Candidates:` line;
  - no `orch.toml` change for this repo;
  - after the release and restart: the next proposal's design names ids printed by `orch-agent ids`, and `state.json` holds them under `ids` until the change merges; for two weeks before and after, count the resolution tickets (`Merge <base> into <name>`) whose resolution renumbered an ADR, `REQ-`, `R-`, DFD or STRIDE id. If such renumbering still happens, or keep-both conflicts at table ends still cost a resolution ticket per pair of parallel changes, file a candidate (for example a `merge=union` attribute for `docs/decisions.md`, or the threat-model split `beads-orch-mynt`).
