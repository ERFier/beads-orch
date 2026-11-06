# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-581 to REQ-586;
- ADR number ADR-0122.

Where the tests go:
- **Unit:** the JSON round trip of every event type, the bus with an in-memory `Outbox` (at most once, restart, failing subscriber, failing store, re-entrant publish, late subscriber, versions), `StateOutbox` on a temporary `state.json` (merge with `save_state`, pruning, bad entries), the plugin-hook mapping and the AST guard. Everything here runs in-process.
- **Integration:** the existing hook tests through the fake `bd` and temporary git repos, plus one test that reads the `outbox` entries a ticket merge and a change merge leave in `state.json`.
- **e2e:** none. The restart case needs no loop: the unit tier shows it with a reloaded store and a new bus.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0122-events-outbox.md` and the security index.
  - The ADR records:
    - design Decisions 1–9 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (the user's approval on 2026-11-05, the two inline hook calls, `beads-orch-lrgb`);
    - that no saving is claimed;
    - the candidate `beads-orch-2c40`, REQ-581 to REQ-586 and the capability `domain-events`.
  - It amends ADR-0119 Decision 2 with the provisional version rule (design Decision 4), until C1 (`beads-orch-td2a`) gives unit records. Add an amendment note at the top of that decision that links ADR-0122.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0122` and the areas `architecture`, `events` and `plugins`.
  - `docs/security/security-requirements.md`: index lines for REQ-581 to REQ-586, as `domain-events: <requirement name>`. No risk is added: the outbox holds only data orch already has (design "Invariants").
  - Files: `docs/adr/0122-events-outbox.md`, `docs/adr/0119-target-architecture.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Events, bus and store

- [ ] 2.1 Event fields and their JSON form (REQ-581 "Round trip", design Decision 7).
  - `core/events.py`:
    - add `row: Mapping[str, object]` to `Event` (keyword field, default an empty read-only mapping, stored read-only like `UnitRecord.data`);
    - add `outcome: str` and `target: str` to `UnitClosed`;
    - add `Event.to_record() -> dict` (`name`, `unit` as `str(UnitRef)`, `version`, `at`, `row` and the subclass fields) and `event_from_record(dict) -> Event`, which raises `ValueError` for an unknown name, a bad unit reference or a field of the wrong type.
  - Files: `src/beads_orch/core/events.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit): "Round trip" for every type in `EVENT_TYPES`, as `test_req581_…`; the refusals of `event_from_record`; the existing tests of `test_core_vocabulary.py` and `tests/unit/test_import_boundaries.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py tests/unit/test_architecture_parity.py`

- [ ] 2.2 The outbox port, the subscriber registry and the bus (REQ-581, REQ-582, REQ-583, design Decisions 1, 3, 4 and 5).
  - `ports/outbox.py` (new): the Protocol `Outbox` with `add`, `pending`, `mark` and `prune`, and the entry type (`key`, `event`, `subscribers`, `delivered`).
  - `services/events.py` (new, standard library, `core` and `ports` only): `SubscriberRegistry.register(name, fn, events)` (a second registration of a name raises `ValueError`); `EventBus(outbox, registry, log, now)` with `publish(*events)` (the version rule of Decision 4, then `drain`) and `drain()` (mark, then call; the log lines of Decision 5; one re-entrant lock).
  - A test `Outbox` in memory lives in the test file, not in `src`.
  - Files: `src/beads_orch/ports/outbox.py`, `src/beads_orch/services/events.py`, `tests/unit/test_event_bus.py` (new).
  - Verify (unit, in-memory outbox):
    - "Event stored before the subscriber runs" and "Repeated key" as `test_req581_…`;
    - every scenario of REQ-582 as `test_req582_…` (the restart by a new bus over the same outbox);
    - every scenario of REQ-583 as `test_req583_…`;
    - "Second merge of a reopened ticket" as `test_req585_…`, at bus level.
  - Gate: `python -m pytest -q tests/unit/test_event_bus.py tests/unit/test_import_boundaries.py`

- [ ] 2.3 The outbox in `state.json` (REQ-581, REQ-586, design Decisions 2 and 8).
  - `store/outbox.py` (new): `StateOutbox` implements `Outbox` over the section `outbox`, reading and writing it only through `state._rewrite_state` under the state lock. `prune(now)` drops rows of fully marked entries and removes them 7 days after `at`. Bad entries are skipped with `events: skipped stored entry <key>: <why>` and pruned.
  - `state.py`: add `outbox` to `_DICT_SECTIONS`.
  - Files: `src/beads_orch/store/outbox.py`, `src/beads_orch/state.py`, `tests/unit/test_state_outbox.py` (new).
  - Verify (unit, temporary `C.state_file`):
    - an entry written by `StateOutbox` survives a later `save_state` of a state loaded before it, and a pass's own changes to other sections are kept;
    - every scenario of REQ-586 as `test_req586_…`;
    - a `state.json` without `outbox` reads as an empty outbox;
    - the existing tests of `tests/unit/test_state.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_state_outbox.py tests/unit/test_state.py tests/unit/test_import_boundaries.py`

## 3. Plugin hooks on the outbox

- [ ] 3.1 Compose the bus and make plugin hooks its subscriber (REQ-582 dispatcher start, REQ-584, design Decisions 1, 3 and 6).
  - `app/events.py` (new): one bus per process over `StateOutbox`, with `util.log` and `util.utc_z`; it registers `plugin-hooks` (`hooks.plugin_hooks`, for `UnitMerged` and `UnitClosed`); `publish(*events)` and `drain()` for legacy modules; a reset function for tests.
  - `hooks.py`: `plugin_hooks(event)` with the mapping of Decision 6. `hooks.emit` keeps its body, its error log and its lock.
  - `loop.py`: call `app.events.drain()` once at dispatcher start, after `load_plugins`.
  - Files: `src/beads_orch/app/events.py`, `src/beads_orch/hooks.py`, `src/beads_orch/loop.py`, `tests/unit/test_plugin_hooks_subscriber.py` (new), `tests/conftest.py` (reset the bus between tests, only if needed).
  - Verify (unit): the mapping of `UnitMerged` and of `UnitClosed` with outcome `unchanged` to the hook calls and their keyword arguments; no hook call for outcome `merged` or for other events; a raising hook logs `hook <name> for <event> failed` as before; the drain at start delivers a pending entry stored before the bus was built.
  - Gate: `python -m pytest -q tests/unit/test_plugin_hooks_subscriber.py tests/unit/test_event_bus.py tests/unit/test_import_boundaries.py`

- [ ] 3.2 Publish from today's call sites and remove the direct hook calls (REQ-584, REQ-585, design Decision 9).
  - `gitops._after_merge`: replace `emit("merged", ...)` by `app.events.publish` of `UnitMerged` (`source` = branch, `target`, `commit` = the target's tip, `row` = the issue) and `UnitClosed(outcome="merged")`, at the same place (after the close and the log line, before the notification); the unit of a change merge is `change:<db>:<change name>`; add `ChangeArchived` when the ticket is the `archive_ticket` of its change record. `finish_merged` reaches the same code.
  - `kinds`: replace `emit("closed_unchanged", ...)` by `publish(UnitClosed(outcome="unchanged", reason=…, target=base, row=i))`.
  - An AST test over `src/beads_orch` finds no call of `emit` with the literal first argument `"merged"` or `"closed_unchanged"` outside `hooks.plugin_hooks`.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `tests/unit/test_plugin_hooks_subscriber.py`, `tests/integration/test_change_merge.py`, `tests/integration/test_events_outbox.py` (new).
  - Verify:
    - unit: "No direct call" as `test_req584_…`;
    - integration (fake `bd`, temporary git repos): "Ticket merge", "Archive ticket merge" and "Failed close" as `test_req585_…`; "Merged hook after a ticket merge" and "Merged hook after a change merge" as `test_req584_…`, extending the existing tests where they already cover the hook;
    - the existing hook tests pass unchanged: `tests/unit/test_extending.py`, `tests/integration/test_req_empty_branch.py` (REQ-113, including "Raising closed_unchanged hook"), `tests/integration/test_change_merge.py`, `tests/integration/test_gitops.py`.
  - Gate: `python -m pytest -q tests/unit/test_plugin_hooks_subscriber.py tests/unit/test_extending.py tests/integration/test_events_outbox.py tests/integration/test_req_empty_branch.py tests/integration/test_change_merge.py tests/integration/test_gitops.py`

## 4. Docs and changelog

- [ ] 4.1 Update the docs, the feature registration and the changelog.
  - `docs/architecture.md`: the new modules in the module map, and the outbox in the state description.
  - `docs/architecture-target.md`: step A1 is done; the provisional version rule until C1 (link ADR-0122).
  - `docs/extending.md` ("Hooks"): `merged` and `closed_unchanged` are delivered through the outbox, at most once per event, also after a restart; a hook that was pending when orch stopped runs at the next start; the arguments are unchanged.
  - `docs/guide/how/prompts-and-plugins.md`: the same in the guide's words, and where the `outbox` section of `state.json` is.
  - Feature registration: the `plugins` feature in `hooks.py` keeps its name and keys; add `docs/architecture-target.md` to its `docs` only if the mechanism-guide test asks for it. No feature is added, because no key, command or prompt is added and nothing is switched on.
  - Fragment: `changelog.d/+beads-orch-2c40.changed.md` (plugin hooks `merged` and `closed_unchanged` go through a persisted outbox: at most once, and a pending one is delivered at the next start; the new `state.json` section `outbox`).
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `docs/guide/how/prompts-and-plugins.md`, `src/beads_orch/hooks.py` (registration, only if needed), `changelog.d/+beads-orch-2c40.changed.md`.
  - Verify (unit): the docs-site, mechanism-guide and feature-registry tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_feature_registry.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate events-outbox --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate events-outbox --strict`

## Workflow follow-up

- After the release, read the `outbox` section of beads-orch's `state.json` on three days. Report the number of entries, the number with a row and the size of the section in bytes. Check that every entry older than 7 days is gone and that every fully delivered entry has no row.
- Over the first two weeks, count the log lines `events: <subscriber> failed`, `events: outbox not written` and `events: skipped stored entry`, and report them. File a bug for each one that is not explained by a plugin's own error.
- After the next restart of `orch run` following a merge, check the log for `events: delivering` and that no `merged` hook ran twice.
