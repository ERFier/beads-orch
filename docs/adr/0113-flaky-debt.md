# ADR-0113: A test that keeps flaking becomes a dispatched fix ticket, counted from the journal

Status: Accepted · Date: 2026-11-04 · Candidate `beads-orch-9tio` · Spec `openspec/changes/flaky-debt` · Builds on [ADR-0022](0022-run-journal-and-usage.md) (run journal), [ADR-0049](0049-gate-profile-journal.md) (gate lines), [ADR-0079](0079-gate-backends.md) (gate backends and the rerun), [ADR-0086](0086-layered-config.md) (key catalogue and classes) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0164](0164-architecture-review.md) (D3): a newly filed flaky ticket also requests an architecture review; [ADR-0166](0166-debt-framework.md) (D3): filing via debt framework; state flaky_debt replaced by debt[flaky-debt]; REQ-558/560 modified; [ADR-0181](0181-gate-command-only-from-metadata.md) (D5). Edited in place: 2026-11-09: new flaky ticket calls app.archreview.request_review (ADR-0164).

> **Note (2026-11-09):** The flaky-debt check is now a detector of the debt framework ([ADR-0166](0166-debt-framework.md)).

*Amendment 2026-11-09:* when the flaky-debt check creates a new ticket (not when it reuses an open one), it also calls `app.archreview.request_review(db, reason)`; see [ADR-0164](0164-architecture-review.md).

## Context

orch reruns a failed code stage of a gate once (`gate_rerun`). When the rerun passes, the gate is *flaky*: orch logs `gate flaky`, sends `gate-flaky`, appends a history entry and a note to the per-repo sink ticket `Flaky tests in the <db> gate`. Nothing turns a test that keeps flaking into dispatched work (proposal "Why").

- **One flaky test was rerun 18 times in about four hours, and nothing filed work for it.** On 2026-11-01, `tests/integration/test_reviewreq_providers_security.py::test_req466_timeout_gives_the_fixed_reason[gitlab]` passed only on its gate rerun 18 times in about four hours, with related `[gitlab]` cases. Each time orch logged `gate flaky`, sent `gate-flaky` and appended a note to `beads-orch-24n4`. The cause, a 0.3 s timeout under load, was fixed only after the supervisor filed `beads-orch-o5mg.35` by hand.
- **The flaky sink is never dispatched.** `beads.flaky_note` creates the sink with priority 3, the label `backlog` and no role, so orch never runs it. From 2026-10-22 the sink `beads-orch-24n4` grew to **230 KB and 103 entries**, until it broke the agent start (`beads-orch-sk7v`, taken by the open change `prompt-budget`). The supervisor gave it a role and compacted it on 2026-11-01.
- **Gate debt already works on demand.** `Reduce gate time of beads-orch` (`gate_target_s` 300, `gate_debt_role`) was filed 13 times from 2026-10-20, and each closed in about 30 to 60 minutes. The user expected flaky tests to be handled the same way (2026-11-01).
- **Flakes are frequent, but the journal cannot count them per test.** Measured on 2026-11-04 over the workspace journal (`runs.jsonl`): beads-orch has **235 rerun gate lines, 111 of them flaky** (80 reruns of a merge gate, 31 of an attempt gate), from 2026-10-28 to 2026-11-04, with 49 on 2026-11-01 alone. **No gate line names its flaky tests**; the test ids exist only in the log, the hook event and the sink's notes.

**No saving is claimed.** A flake costs a rerun and an untrusted verdict, not a failed attempt. Whether the fix tickets lower the number of flaky gates is measured after the release by the Workflow follow-up of `openspec/changes/flaky-debt/tasks.md`.

Code facts this decision fits (design "Context", develop `8bda880e`):

- `gatebackends.run_stage` reruns a failed code stage once with `rerun_tests=result.failed_tests`. When the rerun passes it returns `flaky = (backend, first output tail[-2000:], failed_tests)`. `failed_tests` holds at most 10 ids from `gitops.gate_test_ids`; each fullmatches `gatebackends._ID_OK` and does not start with `-`. They are display only (REQ-6).
- `gitops._journal_run` writes one gate line per run. A rerun has stage `rerun`, `rerun_of` set and `flaky = run.rerun and run.outcome == "passed"`. The line has no test ids. `gitops._record_flaky` logs, appends the history entry, increments `flaky_gates`, emits `gate_flaky`, sends `gate-flaky` and calls `beads.flaky_note`.
- `loop._gate_debt(s)` runs after each merge pass, skips when the journal's size and mtime and the config's mtime are unchanged (`_debt_seen`), reads the journal once and calls `_gate_debt_one` per repo, catching every error. `_gate_debt_one` files through `beads.ensure_ticket(..., closed_ok=False, create=bd_create)` and records `s["gate_debt"][db] = {"ticket", "filed"}`.
- `beads.ensure_ticket` appends `orch-key: <key>` as the last description line and returns an open ticket with that key instead of creating a second one. `beads.key_part(text)` is a 16-hex-digit digest.
- `gitops._selected_cmd`: an attempt gate without a `TEST:` line uses `attempt_test_command`, else `test_command`.
- `config._check_gate_target` validates the gate-target keys and the role (kind `work`) only when `gate_target_s` is set; `doctor._gate_target` warns when the target is set and the journal is off.
- `config.NOTIFY_EVENTS` holds the notification catalogue with its groups.
- `journal.py` imports only `config`, `util`, `state` and `hooks`; it may not import `gatebackends` or `gitops` (dependency direction, `docs/architecture.md`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/flaky-debt`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/flaky-debt). The ADDED requirements have the reserved ids REQ-556..REQ-562; the modified requirement keeps its name.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-556 | Flaky debt is configured per repo | flaky-debt (new) | ADDED |
| REQ-557 | orch counts flaky reruns per test | flaky-debt (new) | ADDED |
| REQ-558 | orch files one ticket per flaky test | flaky-debt (new) | ADDED |
| REQ-559 | The flaky-test ticket carries the data and the rules | flaky-debt (new) | ADDED |
| REQ-560 | The flaky-debt check never stops the loop | flaky-debt (new) | ADDED |
| REQ-561 | Flaky rerun lines name their tests | run-journal | ADDED |
| REQ-562 | orch reports a filed flaky-test ticket | notifications | ADDED |
| — | Every notification is a typed event (`flaky-debt` joins the `info` events) | notifications | MODIFIED |

The new risk is R-210 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-556..REQ-562 and writes the risk text of R-210.

## Decision

### Decision 1: The journal is the count, through a new field `flaky_tests` (REQ-561)

The rerun line of a flaky gate gets `flaky_tests`: the ids the first run's output named, as `gatebackends` already carries them in `flaky`. They are cut to 10 entries of at most 200 characters (`journal._NAME`), each kept only when it fullmatches the test-id pattern and does not start with `-`. The field is written only when the line has stage `rerun`, `flaky` true and at least one id is left; no other gate line has it. `GateRun` gets `flaky_tests: tuple[str, ...] = ()`, and `_journal_run` passes it on.

`journal.py` keeps its **own copy** of the test-id pattern (`journal._TEST_ID`), because it may not import `gatebackends` or `gitops`. An equality test pins it to `gatebackends._ID_OK` (same `pattern`, same `flags`), as ADR-0086's catalogue literals are pinned to their modules.

Rejected:
- **Counting from the sink's notes.** They are free text that people may edit, and the change `prompt-budget` rewrites them in another form.
- **A per-test counter in `state.json`.** It would keep a second copy of journal data, and it could not apply a window to old flakes after a restart.

### Decision 2: A test is its id without a trailing parameter part, and lines are counted (REQ-557)

The group of an id is the id with a trailing `[...]` removed (`tests/a.py::t[gitlab]` becomes `tests/a.py::t`). A flaky line counts once for each group it names, however many cases of the group it names. That is the "per test or per small group" of the candidate: the `[gitlab]` cases of 2026-11-01 share one fix, and one gate is one flake.

Rejected: **one ticket per parametrized case.** It would file several tickets for one cause.

### Decision 3: The window, the recorded time and the open ticket (REQ-557, REQ-558)

For each repo with `flaky_debt_threshold`, the check takes that repo's journal lines with stage `rerun`, `flaky` true and `flaky_tests`, whose `start` lies within the last `flaky_debt_window_days` days and after the group's recorded `flaky_debt[db][group].filed`. When a group's count reaches the threshold:

- if no open ticket carries the orch-key `flaky-debt:<db>:<key_part(group)>`, orch creates one through `ensure_ticket(..., closed_ok=False)` and records `{ticket, filed: now}`;
- if one is open, orch creates nothing and sets `filed` to now. Flakes recorded while the fix is in progress therefore never refile at once after it closes.

Each check files **at most three tickets per repo**, the groups with the highest count first, ties in order of group id. When the cap held some back, the check does not record the journal signature, so the next tick checks again. State entries whose `filed` lies before the window are dropped, because they no longer change any count; this bounds `flaky_debt` by the number of groups that flaked within the window.

Rejected:
- **A fixed count of gates as the window** (like `gate_target_window`). Flakes are rare events, so a window of gates mixes weeks on a quiet repo with hours on a busy one. Days match the candidate's "within a window".
- **No cap.** A loaded host can make ten tests flake in one gate and would file ten P1 tickets at once.

### Decision 4: Priority 1, type bug, a role, opt-in (REQ-556, REQ-558)

The ticket has priority 1, type `bug` and the labels `flaky-debt` and `role:<flaky_debt_role>`, so the normal dispatch runs it. This follows the user rule of 2026-11-01 that design-sized bug fixes are P1. The default role is `impl-complex`: the cause may lie in the test or in the code, and the bundled tester never changes production code. A workspace without that role sets `flaky_debt_role`. The role is validated (kind `work`) only when the threshold is set, as `gate_debt_role` is, so no existing workspace fails to load.

The check is off without `flaky_debt_threshold`, so filing priority 1 tickets is an opt-in. The module `flakydebt.py` registers the Feature `flaky-debt` with `repos.*.flaky_debt_threshold` as its key and `repos.*.flaky_debt_window_days` and `repos.*.flaky_debt_role` as tunes.

Rejected:
- **On by default.** It would file priority 1 tickets in workspaces that never asked for them.
- **The default role `test`**, whose prompt forbids production code.

### Decision 5: The rules travel in a fixed ticket text, not in a prompt mode (REQ-559)

The description starts with `## Flaky test`. It names the repo, the count, the threshold and the window. It says:

- find the cause in the test or the code and fix it;
- reproduce the flake before and after the fix, for example by running the test repeatedly or under load, as the gate does;
- never skip, mark expected-to-fail, delete or weaken the test;
- report the cause and how the fix was checked.

The data is a fenced JSON block written with `json.dumps(..., ensure_ascii=True, sort_keys=True)`: `group`, `cases` (the ids seen, at most 10), and `flakes`, the newest 10 lines as `{ticket, start, stage, command}`, with `stage` from `rerun_of`. The test id appears outside the block only in the title `Fix flaky test <group>`, cut to 120 characters. There is no `TEST:` line, so the attempt gate uses the repo's `attempt_test_command` or `test_command`. The first run's output tail is not copied: the sink and the log keep it, and the fix starts by reproducing.

Rejected:
- **A flaky-test mode in `tester.md` or `worker.md`**, like the tester's gate-debt mode. It changes a prompt contract for rules that fit in the ticket.
- **The test id as the ticket's gate command.** Test ids are display only (REQ-6).

### Decision 6: No placement in the change that added the test

The candidate suggests filing the ticket in the change that added the test when the test is new on the integration branch. orch would have to find which change added a test id: a mapping from untrusted ids to git history that the journal does not record. A flake on an integration branch already lands in the repo, and the fix ticket is a normal ticket that can be linked by hand.

Rejected for now: **placing the ticket in the adding change.** A later candidate can add it when the data shows flakes of new tests.

### Decision 7: No quarantine

Rejected: **a quarantine list for attempt gates.** It would let an agent's attempt pass with a test that orch removed from the gate. That is a rule about which tests the gate runs and needs a decision of its own. The rerun already keeps a flaky test from costing an attempt.

### Decision 8: Notification `flaky-debt`, info (REQ-562, modified "Every notification is a typed event")

When orch files a ticket, it sends the `info` event `flaky-debt` (fixed title `Flaky test ticket`) with the ticket's id, title and database, and logs

```
<db>: filed <id> (flaky test <group>: <n> flakes in <d> days)
```

It is `info` because orch dispatches the ticket itself and needs no human. A check that files nothing (including the open-ticket case) sends nothing. The per-gate `gate-flaky` event stays unchanged.

Rejected: **an `action` event.** No human step is needed; the ticket runs through the normal dispatch.

### Non-goals (proposal "Out of scope")

- The form of the sink's notes: `beads.flaky_note`, `FLAKY_DESC` and the acceptance-gate requirement "Flaky gate passes are recorded" stay unchanged (the change `prompt-budget`, REQ-530, rewrites the notes).
- Placing the ticket in the change that added the test (Decision 6) and a quarantine list (Decision 7).
- Raising the priority of an open fix ticket or appending to it on later flakes: its priority is already 1, and an appending note is the unbounded growth this change avoids.
- A new mode in a bundled prompt (Decision 5).
- Setting the keys in this repo's `orch.toml`: a Workflow follow-up.

## Invariants

- **No push, no tag, no branch move and no merge.** The change only creates Beads tickets and journal fields.
- **Hooks never stop the loop.** No hook event is added. The check catches and logs every error, as `_gate_debt` does (REQ-560).
- **Untrusted data.** Test ids and gate commands never become a command, an argument, a path or a gate command. They are written only into the title and the escaped JSON block. The orch-key holds a digest (`key_part`), not the id.
- **Bounded output.** One open ticket per group, no appended notes, at most three new tickets per repo per check, `flaky_tests` at most 10 ids of at most 200 characters, `flaky_debt` pruned to the window.
- **No runtime dependency** (ADR-0004): `flakydebt.py` uses the standard library only.

## Consequences and risks

- **New (contract additions, all optional and additive):**
  - `orch.toml` keys under `[repos.<db>]` (catalogue in `confkeys.py`, ADR-0086):

    | Key | Type and range | Default | Class | Checked |
    |---|---|---|---|---|
    | `flaky_debt_threshold` | integer `>= 1` | unset (check off) | `gate` | always |
    | `flaky_debt_window_days` | integer `1..90` | `7` | `gate` | always |
    | `flaky_debt_role` | a configured role of kind `work` | `impl-complex` | `policy` | only when `flaky_debt_threshold` is set |

    A wrong value fails config load naming the repo and the key (`ConfigError`, exit 2). `orch doctor` warns when a threshold is set while `[general] journal` is off or `gate_rerun` is empty.
  - the `state.json` entry `flaky_debt`: `{db: {group: {"ticket": str, "filed": str}}}` (`filed` in the Z form of `util.utc_z`), written by orch only; a malformed entry counts as absent and is logged.
  - the journal field `flaky_tests` (list of str) of gate lines with stage `rerun` and `flaky` true; readers accept lines without it.
  - the Beads label `flaky-debt` on the fix tickets.
  - the `info` notification event `flaky-debt`, title `Flaky test ticket`.
  - the orch-key `flaky-debt:<db>:<key_part(group)>` in the fix ticket's description.
  - the new module `flakydebt.py` and the Feature `flaky-debt`.

  No CLI command, CLI option, hook event, result-file field or dependency is added.
- **Unchanged:** the rerun, the `gate_flaky` hook, the `gate-flaky` notification, the history entry, `flaky_gates` and the sink ticket.
- **R-210: forged or noisy test ids file priority 1 tickets.** Code under test controls its output and can name any id that matches the test-id pattern, which makes orch file fix tickets for tests that never flaked. Mitigations: only lines of a gate that failed and then passed on its rerun count; the threshold and the window apply; at most three tickets per repo per check; one open ticket per group; the id never becomes a command. The tickets are visible and closed like any other. (The risk text in the register is written by the security-architecture ticket.)
- **A flake that the first run's output does not name is not counted.** Accepted: the line keeps `flaky` true, and the sink and the log still record the gate.
- **Clock and journal gaps.** With the journal off the check does nothing, and `orch doctor` warns.

### Migration

**None required.** The keys are optional and the check is off by default. Without `flaky_debt_threshold` nothing changes, apart from the new `flaky_tests` field on flaky rerun lines, which older readers ignore.

To use it, a workspace:
1. sets `flaky_debt_threshold` (and optionally `flaky_debt_window_days`, `flaky_debt_role`) under `[repos.<db>]`;
2. makes sure `[general] journal` is on (the default) and `gate_rerun` is set for the repo, else there is nothing to count (`orch doctor` warns);
3. keeps a role of kind `work` named `impl-complex`, or sets `flaky_debt_role` to one.

Rollback: remove the three keys before downgrading. An older orch checks keys against its own catalogue: in the workspace `orch.toml` it skips an unknown key silently (non-strict layer), but in a strict layer (the user, team and repo layer files, `layers.STRICT_SCOPES`) it fails config load with `unknown key repos.<db>.flaky_debt_threshold`. The `flaky_debt` state entry and the `flaky_tests` journal field are ignored by an older orch; open fix tickets stay ordinary tickets with a role and are dispatched as such.

## Implementation guidance

The tasks of `openspec/changes/flaky-debt/tasks.md` cut the work.

### New module `flakydebt.py`

Standard library only. **Dependency direction:** imported only by `loop`; it imports `config`, `journal`, `beads`, `notify`, `util` and the feature registry of `hooks` (`Feature`, `register_feature`), never `loop`, `kinds` or `agents`. It is added to `hooks.BUILTIN_FEATURE_MODULES` because it registers the Feature `flaky-debt`. `docs/architecture.md` gets a module row and the direction `config`/`util`/`journal`/`beads`/`notify` ← `flakydebt` ← `loop`.

```python
# flakydebt.py
MAX_TICKETS = 3  # per repo per check (Decision 3)
MAX_FLAKES = 10  # newest flakes in the JSON block (Decision 5)
MAX_CASES = 10
TITLE_MAX = 120
LABEL = "flaky-debt"


def group_of(test_id: str) -> str:
    # strip one trailing "[...]"; "tests/a.py::t[gitlab]" -> "tests/a.py::t"
    ...


def count(
    lines: list[dict], db: str, now: datetime, window_days: int, recorded: Mapping[str, str]
) -> dict[str, list[dict]]:
    # group -> counted lines (stage "rerun", flaky is True, list flaky_tests, repo == db,
    # start within the window and after recorded[group]); one line counts once per group
    ...


def ticket_text(
    db: str, group: str, cases: list[str], flakes: list[dict], threshold: int, window_days: int
) -> tuple[str, str]:
    # (title, description) of Decision 5; JSON via json.dumps(ensure_ascii=True, sort_keys=True)
    ...


def check(s: dict, lines: list[dict]) -> bool:
    # all repos; returns False when the cap held tickets back (caller keeps the signature unset);
    # catches and logs every error per repo (REQ-560)
    ...
```

### Touch points

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/security-requirements.md` (REQ-556..REQ-562), `risk-register.md` (R-210), threat model | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Journal field | `journal.py`: `_TEST_ID` (copy of `gatebackends._ID_OK`), gate-line field `flaky_tests` (≤ 10 ids, ≤ 200 chars, only when flaky and non-empty); `gitops.GateRun.flaky_tests: tuple[str, ...] = ()`, `_journal_run` passes it; `gatebackends`/`gitops` hand the first run's `failed_tests` to the rerun's `GateRun` | 1 | `tests/unit/test_journal.py` (`test_req561_…`, pattern equality test), `tests/integration/` gate that fails then passes through a real gate shell |
| Keys | `confkeys.py` (three keys, classes as above), `config.py` (`_check_flaky_debt(repos, roles)` beside `_check_gate_target`), `doctor.py` (warning) | 4 | `tests/unit/test_config*.py` (`test_req556_…`), doctor unit test |
| Count and filing | `flakydebt.py` (above); `loop.py` calls `flakydebt.check` after the merge pass next to `_gate_debt`, with its own journal signature | 2, 3, 4 | `tests/unit/test_flakydebt.py` (`test_req557_…`, `test_req558_…`, `test_req560_…`, `bd` stubbed); `tests/integration/` filing through the fake `bd` |
| Ticket text | `flakydebt.ticket_text` | 5 | `tests/unit/test_flakydebt.py` (`test_req559_…`, a command containing `\nTEST: rm -rf .`) |
| Notification | `config.NOTIFY_EVENTS` (`flaky-debt`, `info`, `Flaky test ticket`); `flakydebt.check` calls `notify.event` | 8 | notification catalogue unit test (`test_req562_…`) |
| Docs, changelog | `docs/guide/how/flaky-debt.md` (new), link from `docs/guide/how/flaky-tests.md`, `docs/architecture.md`, `docs/reference/configuration.md` (generated), `orch.toml` templates; `changelog.d/+flaky-debt.added.md` | all | `tests/unit/test_docs_site.py` |

No e2e test: no loop behaviour needs a program driven end to end that a lower tier cannot show.

Error paths:
- unreadable journal or journal off: no lines, nothing filed, no error;
- a malformed `flaky_debt` entry (not a dict, or without string `ticket`/`filed`, or an unparsable `filed`): logged once and treated as absent;
- `bd` fails on create: logged; no `flaky_debt` entry for that group; the next tick runs normally;
- a journal line with a non-list `flaky_tests` or non-string entries: the bad entries are skipped;
- invalid keys: `ConfigError` naming the repo and the key, exit 2.

Tickets that change the journal gate line, the rerun hand-off in `gatebackends`/`gitops`, or the parsing of journal and state data in `flakydebt.py` are `security-sensitive`.
