# Proposal

## Why

- **The decisions file is large and only its tail reaches agents.** Observed 2026-10-29: `docs/decisions.md`, this repo's `decisions_file`, is 141 KB with 77 one-line entries. 65 of them summarize an ADR, often in several hundred words. 12 record a decision without an ADR, mostly general answers documented by "Document decision from <question>" tickets. `state.decisions_text` puts only the last 5000 characters into the prompt: on that day, the last 2 of 77 entries. The 12 decisions without an ADR, which no ADR file repeats, are invisible to agents.
- **The file causes merge conflicts.** Every branch that records a decision appends at the end of the file. On 2026-10-29 merge-resolve ran six times for this file alone (`16b7`, `7761`, `opdc`, `cmtm`, `kh0z` and one more). This matters more once changes run in parallel (`beads-orch-qe0f`).
- **It is not a general mechanism.** The `decisions_file` key makes the path configurable, but every repo still needs its own file in its tree. The user also wants the decisions out of the user documentation: the docs site lists the file under "Ideas and decisions".
- **Onboarding needs an import path.** Converting an existing project to orch (`beads-orch-b3d`, skill `orch-onboard`) has to bring in the project's existing decision sources (ADR folder, decision log) without creating a `decisions_file`. This repo's migration should use the same path.
- **No saving is claimed.** Fewer merge conflicts and a bounded prompt part are expected effects. Whether merge-resolve still runs for decisions is a check of the Workflow follow-up, not a claim.

This change takes the candidate `beads-orch-x8fk` (decisions as Beads decision records instead of a `decisions_file`, including the reusable import path from its notes).

Candidates: beads-orch-x8fk

## What Changes

- **Decision records.** A decision is one Beads issue of the built-in type `decision` in the repo's Beads database, with the label `decision`. Its description is the decision text and its source (the ticket, the ADR, the import). orch creates these records. Agents do not.
- **A registry makes them rules.** orch keeps every accepted record in a new state map `decisions`: the record id, a SHA-256 digest of the stored title and description, its date, ADR, areas, change, scope and `superseded_by`. Only a registered record whose text still matches its digest counts as a decision. This separates reviewed decisions from anything an agent or human writes into Beads directly, and from `bd memories`, which stay unreviewed notes.
- **Writers report a decision in the result file.** The new optional result-file field `decision` (`text`, optional `adr`, `areas`, `supersedes`) carries one decision per work ticket. orch checks it, adds it to the commit body and to the review ticket, and creates the record before the merge. It registers the record when the ticket merges into the base branch. A ticket inside a change registers it with the change scope at its merge into the integration branch, and the change merge moves it to the base scope. An unmerged branch never changes the rules other tickets see.
- **A decision alone is reviewed.** A ticket that changes no file but reports a decision is no longer closed without review. orch commits an empty commit holding the decision and sends the ticket to review and merge like any other.
- **Supersession.** `supersedes` names registered records that the new decision replaces. At registration orch marks them `superseded_by` and links the records with a `supersedes` dependency.
- **The prompt part selects instead of cutting.** "Project decisions" lists every registered decision without an ADR that is not superseded, plus decisions with an ADR whose areas match one of the ticket's `area:` labels, plus the decisions of the ticket's own change. Each decision is one line, within 6000 characters, and the part names how many it left out. Superseded and changed records are left out. Pending general answers are listed as today.
- **Commands.** `orch decisions import --repo <db> <path> [--dry-run] [--only <key>]...` reads a decision log or an ADR folder and creates and registers one record per entry, idempotently. `orch decisions list --repo <db>` shows the registry with each record's state. `orch decisions accept --repo <db> <id>...` registers existing `decision` records a human vouches for.
- **Prompts.** `architect.md` and `system-architect.md` report the decision in the result field instead of writing a line to `$DECISIONS`. The sequential-id rule of `proposer.md`, `worker.md` and `system-security-architect.md` no longer names `$DECISIONS`. `planner.md` and `openspec-input.md` tell planners to label tickets `area:<capability or module>`. The "Document decision" ticket asks for the result field. First lines are unchanged.
- **`decisions_file` is deprecated.** It stays readable for one release: its tail is still shown, and `orch ids` still scans it while it is configured. `orch doctor` warns that it is deprecated and names `orch decisions import`. The `orch init` templates no longer set it.
- **Docs:** a new ADR amending ADR-0014 (the decision-documentation ticket) and ADR-0058 (the docs site lists the decisions file); the docs site drops `docs/decisions.md` from its navigation; `docs/architecture.md`, `docs/extending.md`, `docs/reference/labels.md`, `docs/reference/result-file.md`, `docs/agents/architect.md`, the security docs and one `added` and one `changed` fragment (the deprecation).

New result-file field: `decision`. New state map: `decisions` (per repo, keyed by record id). New CLI commands: `orch decisions import`, `orch decisions list`, `orch decisions accept`. New labels: `decision`, `area:<name>`; new Beads dependency type used: `supersedes`; new ticket type used: `decision`. No new `orch.toml` key, journal field, hook event, kind, placeholder, environment variable or dependency. One new module, `decisions.py`. `tests/fakes/` gains the `decision` result field in the fake agent's architect branches. Not BREAKING: every configuration that loads today still loads, `$DECISIONS` and `$SYS_DECISIONS` still render for copied prompts, and a `decisions_file` is still read.

Out of scope:
- Removing the `decisions_file` key and the `$DECISIONS` placeholders (a later release, after this one's deprecation).
- Deleting `docs/decisions.md` and editing `openspec/config.yaml` in this repo: both happen after the import (Workflow follow-up).
- Records for decisions of other kinds (risks, memories); `bd memories` stay unreviewed notes.
- The `orch-onboard` skill itself (`beads-orch-b3d`); it will call `orch decisions import`.
- Parsing supersession out of imported text: imported records have no `superseded_by`.

## Capabilities

### New Capabilities

- `decision-records`: decision records in Beads, their registry, the result field `decision`, review of a decision-only ticket, supersession, the prompt part, the commands `orch decisions import`, `list` and `accept`, the prompt rules and the deprecation of `decisions_file` (REQ-357 to REQ-366, added).

### Modified Capabilities

(none)

## Impact

- **Code:**
  - `decisions.py` (new): record creation and read-back, the registry, the prompt selection, import, list and accept.
  - `state.py`: `decisions_text` uses the selection; `add_pending_decision` writes the new ticket text; `load_state` defaults `decisions`.
  - `kinds.py`: checks the `decision` field, keeps it in the ticket state, adds it to the review ticket, and does not close a decision-only ticket without review.
  - `gitops.py`: `commit_all` may commit empty; the decision goes into the commit body; `do_merge` and `_merge_change` create and register records.
  - `cli.py`: the `decisions` command group. `doctor.py`: the deprecation warning. `agents.py`: the source label of the part.
  - Bundled prompts and both `orch init` templates.
  - `tests/fakes/agent`: the architect branches report `decision`.
- **Tests:** offline. `tests/unit` covers the field checks, the selection and the registry; `tests/integration` covers records, merges, import, list and accept with the fake `bd` in a temporary git repo. One unit expectation changes because the spec changes the part's source label; the fake architects no longer write `decisions.md`, which no test reads.
- **Docs:** the new ADR-0074, the status lines of ADR-0014 and ADR-0058, `docs/decisions.md` (its last line, as long as the file exists), `docs/index.md`, `docs/conf.py`, `docs/architecture.md`, `docs/extending.md`, `docs/reference/labels.md`, `docs/reference/result-file.md`, `docs/agents/architect.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `changelog.d/+decision-records.added.md`, `changelog.d/+decision-records.changed.md`.
- **Invariants:** no push, tag or new branch move. Merges still go through `merge_into`, and the empty decision commit is an ordinary branch commit. Hooks are untouched. Agent output stays untrusted data: the decision text reaches only a Beads description, a commit body and the prompt, cleaned and cut, and is never run.
