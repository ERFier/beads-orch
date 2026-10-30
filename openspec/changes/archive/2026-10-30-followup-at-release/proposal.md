# Proposal

## Why

- **This repo no longer releases after every change.** On 2026-10-29 the user moved beads-orch from a release after every change merge to releases on demand (a stability fix, else about one a day). `[repos.beads-orch.pipeline] steps` is now `["close-candidates", "propose", "plan"]`. The supervisor puts `release`, `command:install`, `restart-self` and `follow-up` back by hand for a change merge that should be released.
- **The follow-ups of unreleased change merges are lost.** The `follow-up` step (ADR-0062, `pipeline._follow_up`) files a ticket only for the change of its own run, and only when that run has a tag; otherwise it is done with `follow-up skipped: nothing released in this run`. The config check refuses `follow-up` without an earlier `release` step (`config._check_pipeline_table`). So when a release combines several changes, only the last one's follow-up is filed. The Workflow follow-ups of every change merged in a run without a release are never filed, although their post-release items become due at the next release.
- **The lost sections carry real checks.** The Workflow follow-ups of `host-in-journal` (name the host, check the journal fields after the first gates) and `notification-routing` (check the released notification) are post-release checks. Today the supervisor files them by hand. Losing them silently undoes ADR-0062 for every workspace that does not release after each change.
- **No saving is claimed.** The change makes sure no follow-up is lost; it claims no time saving.

This change takes the candidate `beads-orch-kfbx` (the candidate's preferred proposal: file at the change merge, add the version at the release).

Candidates: beads-orch-kfbx

## What Changes

- **The `follow-up` step files at every change merge.** In a run without a tag it no longer skips. It reads the archived section as today and creates one `human-task` ticket `Workflow follow-up of <change> (unreleased)`, with the same quoting, links and labels as today. Its header says that the change is merged but not released yet and that it ships with the next release, so items before the release can be done at once.
- **The release adds the version.** The step records each `(unreleased)` ticket in the repo's pipeline entry (new state field `unreleased`). In a run with a tag, the step first versions every recorded ticket that is still open: title `Workflow follow-up of <change> (v<version>)` and the note `released as v<version> (pipeline run <run>)`. Then it files the run's own follow-up with the version, as today. A recorded ticket closed before the release is dropped from the record with a log line, not reopened.
- **This happens in any run with a tag.** A run started by `orch pipeline start` or in a Spec Kit repo still versions the recorded tickets, then skips its own follow-up with today's message.
- **One ticket per change merge.** A resumed run that already recorded its ticket files no second one.
- **A release after every change gives today's result:** one ticket per change, titled with its version, and nothing recorded.
- **The config check is relaxed.** `follow-up` no longer needs a `release` step. When `steps` lists both, `follow-up` must still come after `release` (same message as today). `orch doctor`'s feature `follow-up` now applies to every repo pipeline, not only to pipelines with `release`.
- **Docs:** a new ADR amending ADR-0062 and its line in `docs/decisions.md`; `docs/extending.md` (Workflow follow-up, the step table, the config errors); the state table in `docs/architecture.md`; CP39 in `docs/security/threat-model.md`; the index line of the new requirement in `docs/security/security-requirements.md`; one `changed` fragment.

New state field: `unreleased` in the pipeline entry `s["pipeline"][<db>]` (a list of `{"ticket", "name", "run"}`, at most 50; older versions ignore it). No new `orch.toml` key, step name, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. `tests/fakes/` gains `bd update --title` in both fake `bd` programs. Not BREAKING: every configuration that loads today still loads. A pipeline with `release` before `follow-up` gets the same ticket as today when it releases; it now also gets an `(unreleased)` ticket when a run releases nothing.

Out of scope:
- Acting on the follow-up's content (orch never edits `orch.toml`; closing candidates stays the `close-candidates` step).
- A Spec Kit counterpart of the section.
- The candidate's alternative (filing at the release for every change archived since the previous tag).
- Reopening a follow-up ticket that a human closed before the release.
- Changing this repo's `orch.toml` before the release that ships the change (Workflow follow-up of `tasks.md`).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-pipeline`: the `follow-up` step files a ticket at every change merge, `(unreleased)` without a tag (REQ-326, modified); a release versions the recorded tickets (REQ-356, added); `follow-up` needs `release` before it only when both are listed (REQ-327, modified).
- `workspace-doctor`: the feature `follow-up` applies to every repo pipeline (REQ-341, modified).

## Impact

- **Code:**
  - `pipeline.py`: `_follow_up` files `(unreleased)` tickets, keeps the new entry field `unreleased` (loaded field by field, kept by `_begin`, capped at 50) and versions it in a run with a tag; `follow_up_text` gets the unreleased header; the feature `follow-up` applies to every pipeline.
  - `beads.py`: one helper that sets a ticket's title and appends a note in one `bd update` call.
  - `config.py`: `_check_pipeline_table` refuses `follow-up` before `release` only when both are listed.
  - `tests/fakes/bd` and `tests/fakes/bd-go/main.go`: `update --title`.
- **Tests:** offline, in `tests/unit` (ticket text, entry loading, config check, doctor feature) and `tests/integration` (the step in a temporary git repo with the fake `bd`: two merges without a release, then one release). No new e2e test. Two existing expectations change because the spec changes: the `["follow-up"]` case of `test_req327_follow_up_needs_release` now loads, and the "Nothing released" case of `test_req326_skips` now creates an `(unreleased)` ticket.
- **Docs:** the new ADR, ADR-0062 status line, `docs/decisions.md`, `docs/extending.md`, `docs/architecture.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `changelog.d/+followup-at-release.changed.md`.
- **Invariants:** no push, tag, merge or branch move; the step reads git objects and creates or updates tickets. Hooks never stopping the loop is untouched. The section text stays untrusted: it reaches only the ticket description. The new title and note use only the checked change name, the checked version and orch's run id.
