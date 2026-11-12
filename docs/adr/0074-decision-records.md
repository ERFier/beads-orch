# ADR-0074: Decisions are Beads records that orch registers at the merge

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-x8fk` · Spec `openspec/changes/decision-records` · Amends ADR-0014 (the text of the decision-documentation ticket; routing unchanged) and ADR-0058 (the toctree "Ideas and decisions" no longer lists `docs/decisions.md`) · Builds on ADR-0044 Decision 5 (requirements in specs) and ADR-0051 (`id_scan`) · Amended by ADR-0076 (decisions retire)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0076](0076-decisions-retire.md) (D2, D8): registry gains human writer and retired field; fourth command retire; [ADR-0107](0107-prompt-budget.md) (D7): prompt budget caps and cuts the decisions part per tool (layering unverified).

## Context

- **The decisions file is large and only its tail reaches agents.** Observed 2026-10-29: `docs/decisions.md`, this repo's `decisions_file`, is 141 KB with 77 one-line entries. 65 of them summarize an ADR, often in several hundred words. 12 record a decision without an ADR, mostly general answers documented by "Document decision from <question>" tickets. `state.decisions_text` puts only the last 5000 characters into the prompt: on that day, the last 2 of 77 entries. The 12 decisions without an ADR, which no ADR file repeats, are invisible to agents.
- **The file causes merge conflicts.** Every branch that records a decision appends at the end of the file. On 2026-10-29 merge-resolve ran six times for this file alone (`16b7`, `7761`, `opdc`, `cmtm`, `kh0z` and one more). This matters more once changes run in parallel (`beads-orch-qe0f`).
- **It is not a general mechanism.** The `decisions_file` key makes the path configurable, but every repo still needs its own file in its tree. The user also wants the decisions out of the user documentation: the docs site lists the file under "Ideas and decisions" (ADR-0058).
- **Onboarding needs an import path.** Converting an existing project to orch (`beads-orch-b3d`, skill `orch-onboard`) has to bring in the project's existing decision sources (ADR folder, decision log) without creating a `decisions_file`. This repo's migration should use the same path.
- **No saving is claimed.** Fewer merge conflicts and a bounded prompt part are expected effects. Whether merge-resolve still runs for decisions is a check of the Workflow follow-up, not a claim.
- **Code facts the decisions rely on** (`src/beads_orch/state.py`, `agents.py`, `kinds.py`, `gitops.py`, `beads.py`, the fakes; ADR-0014, ADR-0051, ADR-0058):
  - *The prompt part today.* `state.decisions_text(db)` reads, for the repo and (outside single-repo mode) the system repo, the file `decisions_file` from the repo checkout and keeps its last 5000 characters (`### System decisions` / `### Decisions in <db>`). Then it lists the pending general answers (`### ... (answered, not yet documented)`). `agents.ticket_context_parts` adds it as part `decisions` with the source `project decisions <decisions_file>`, before the part `memory` (`bd memories`, "unreviewed notes").
  - *General answers* (`state.record_answer(..., general=True)` → `add_pending_decision`). orch creates `Document decision from <qid>` (`role:arch` or `role:system-arch`, `branch:docs`, type `chore`, inside the blocked ticket's epic and change when there is one, ADR-0014) with the text "Record it: one line in the decisions file, or an ADR …". It appends `{"doc_ticket", "text"}` to `<data>/decisions/<db>.jsonl`. `pending_decisions` keeps the lines whose doc ticket is not closed.
  - *Writers.* `architect.md` item 4 and `system-architect.md` item 3 tell the agent to append `- YYYY-MM-DD [ADR-NNNN] <decision>` to `$DECISIONS`. `proposer.md`, `worker.md` and `system-security-architect.md` name `$DECISIONS` in their sequential-id rule. `$DECISIONS` and `$SYS_DECISIONS` render `decisions_file` (`agents._REPO_KEY_NAMES`, `_SYSTEM_KEY_NAMES`). The fake agent's system architect writes `decisions.md`.
  - *A work result* (`kinds` work path). orch commits with `commit_all(path, subject, body)`, which makes no commit when nothing is staged. With `run_tests`, a tree equal to the base tree is closed as `no change: already on <base>` without review. Otherwise a review ticket `Review <title>` is created with the implementer's summary, or `merge_or_hold` runs. `new_mitigations` is the precedent of a role-specific result field that orch turns into Beads tickets.
  - *Merges.* `gitops.do_merge` merges a ticket into its target with `merge_into` and then closes it (`Merged into <target>`). A ticket inside a change merges into the change's integration branch. `_merge_change` merges the integration branch into the base branch.
  - *Ids.* `gitops.id_scan` scans `adr_dir`, `security_dir` and `decisions_file` on every local branch (ADR-0051). This repo's `decisions_file` holds no id that its ADRs and security docs do not hold too.
  - *Beads.* `bd create -t decision` is a built-in type ("Architecture decision record"). `bd dep add <a> <b> --type supersedes` is a built-in dependency type. Both fake `bd` programs store any `-t` and any `--type` and support `list --all --label <l> --limit 0`. Agents can run `bd` in their environment (`bd remember`), so an agent can create any issue.
  - *Docs site.* `docs/index.md` lists `/docs/decisions` in the toctree "Ideas and decisions", next to `/docs/ideas` and `/docs/adr/*` (ADR-0058). The build is strict, so a page outside every toctree fails unless it is excluded.

This ADR takes the candidate `beads-orch-x8fk` (decisions as Beads decision records instead of a `decisions_file`, including the reusable import path from its notes).

Goals: one way to record decisions for every repo orch serves, with no file convention and no file every branch appends to; decisions stay reviewed rules, apart from `bd memories`, and nothing an agent writes into Beads directly becomes a rule; a decision applies once its ticket merges, and not before; a bounded, relevant prompt part that does not grow with the project's age; one idempotent import path for this repo's migration and for onboarding. Non-goals: removing `decisions_file` in this release; inferring supersession or binding force from imported text; semantic or keyword search over decisions.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements of the new capability `decision-records` have the reserved ids REQ-357 to REQ-366 (class `spec`).

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-357 | Decision records are created only by orch | decision-records | ADDED |
| REQ-358 | Only registered, unchanged records are decisions | decision-records | ADDED |
| REQ-359 | The result field decision is checked | decision-records | ADDED |
| REQ-360 | A decision applies when its ticket merges | decision-records | ADDED |
| REQ-361 | A ticket that only reports a decision is reviewed | decision-records | ADDED |
| REQ-362 | A later decision supersedes an earlier one | decision-records | ADDED |
| REQ-363 | The project decisions part selects decisions | decision-records | ADDED |
| REQ-364 | orch decisions import creates records idempotently | decision-records | ADDED |
| REQ-365 | orch decisions list and accept show and vouch for records | decision-records | ADDED |
| REQ-366 | The decisions file is deprecated | decision-records | ADDED |

## Decision

### Decision 1: A decision is a Beads record of type `decision`, created by orch (REQ-357)

A decision record is one Beads issue in the repo's database (the system repo's for a system decision):

- type `decision`, priority 4, no parent, no `role:` label (so orch never dispatches it);
- labels `decision`, one `area:<name>` per area, and `change:<name>` when the writing ticket has one;
- title: the decision text cut to 80 characters at a word boundary;
- description: the decision text, a blank line, then `Source: <source>` (`ticket <tid>` with `, ADR <adr>` when given, or `import <key> from <path>`);
- created open and closed once it is registered (Decision 4).

The new module `decisions.py` owns the record. It creates it with `bd_create` and reads it back once with `beads.issue`. Every write of orch to a record goes through this module.

Rejected:

- **A file per decision in the repo** (for example `docs/decisions/<n>.md`). This keeps a file convention every repo has to adopt, and it still grows the tree. The user asked for a mechanism that works for every repo with a Beads database.
- **The state as the only store.** Humans could not see, search or link decisions in Beads. The state keeps only the trust data (Decision 2).
- **Agents create the record and orch confirms it at merge** (from the candidate). An agent-created record exists, with any text, before review. orch would have to compare it with something reviewed anyway, and an agent could change it between confirmation and use.

### Decision 2: A registry in the state tells reviewed records from the rest (REQ-358)

The new top-level state map `decisions` holds, per repo, one entry per accepted record:

```text
{"decisions": {"<db>": {"<record id>": {
  "sha": "<sha256 of title + \"\\n\" + description as bd stored them>",
  "date": "YYYY-MM-DD", "adr": "ADR-0074" | null, "areas": ["<name>", ...],
  "change": "<name>" | null, "scope": "base" | "change:<name>",
  "superseded_by": "<record id>" | null, "source": "ticket:<tid>" | "import:<key>" | "accept"}}}}
```

- `load_state` defaults it to `{}`. Entries are loaded field by field; an entry with a bad id, a `sha` that is not 64 hex digits or a bad `scope` is dropped with a log line. `save_state` merges it per entry like the other top-level maps.
- A record is a **decision** only when its id is registered, its `issue_type` is `decision` and the SHA-256 of its current title and description equals `sha`. A record whose text changed is left out of the prompt. The log has `decisions <db>: <id> changed since it was recorded, left out` once per id and process, and `orch decisions list` shows it as `changed`.
- The digest is taken over the text that `bd show --json` returns right after the creation, so a normalization by `bd` does not mark a fresh record as changed.
- Only `decisions.py` writes the map: at a merge (Decision 4), by `orch decisions import` and by `orch decisions accept` (Decision 8). No `orch-agent` command writes it.

The areas, ADR, change and supersession that the prompt part uses come from the registry, not from the record's labels or links. Labels and links are a mirror for humans.

Rejected:

- **A label that marks reviewed records** (for example `decision:reviewed`). Agents can run `bd label add`.
- **Trusting every issue of type `decision`.** Any agent run can create one.
- **The text itself in the state.** It would make Beads a copy of the state. The digest keeps Beads as the store and still detects a change.
- **A signature or HMAC over the record.** It needs a key orch would have to keep, and it protects against no more than the state already does: an actor who can write `state.json` is out of scope (A6, ADR-0044).

### Decision 3: Writers report a decision in the result field `decision` (REQ-359)

A work result may carry one decision:

```json
{"status": "done", "summary": "...",
 "decision": {"text": "One sentence.", "adr": "ADR-0074",
              "areas": ["agent-prompts"], "supersedes": ["app-1a2"]}}
```

orch checks the field when the result is `done`, before the commit:

- the field is an object; `text` is a string that, after `approval.clean`, is 1 to 600 characters on one line;
- `adr`, when given, matches `ADR-[0-9]{4,6}`;
- `areas`, when given, is a list of at most 5 distinct strings matching `[a-z0-9][a-z0-9-]{0,39}`;
- `supersedes`, when given, is a list of at most 5 distinct ids of registered records of the same repo that are not superseded;
- other keys inside the object are ignored.

A field that fails a check fails the attempt with `decision: <what is wrong>`, so the agent's next attempt can fix it. A result without the field has no decision. orch keeps the checked value in the ticket state as `st["decision"]`. Any work role may report it; the bundled prompts tell only the architect roles to (Decision 9).

The checked text goes into three places, each cleaned and cut as above:

- the commit body of the ticket's commit, as a paragraph `Decision: <text>`;
- the review ticket's description, as a line `Decision to record: <text>`;
- the record (Decision 1).

Rejected:

- **Reading the decision from new ADR files at the merge.** ADR formats differ between repos, and decisions without an ADR (12 of 77 here) have no file.
- **A list of decisions per result.** One ticket records one decision. A second decision needs its own ticket, as a second ADR does today.
- **Dropping an invalid field with a log line.** The agent would never learn that its decision was lost.

### Decision 4: A decision applies when its ticket merges (REQ-360)

The record is created before the merge, and it is registered at the merge:

1. In `do_merge`, before `merge_into`, orch creates the record if `st["decision"]` has none yet and saves `record` and `sha` in `st["decision"]`. A failing `bd create` or `bd show` returns `(False, "decision record not created: <Type>", "env")`, and the ticket is held like other environment failures. A later merge attempt reuses the record.
2. After a successful `merge_into`, orch registers the record. The scope is `base` when the target is the base branch, and `change:<name>` when the target is the change's integration branch. The date is the merge date. Then orch closes the record with `Recorded at the merge of <tid> into <target>`. A failing close is logged and changes nothing else: the registry is the rule.
3. When `_merge_change` merges a change, every entry with scope `change:<name>` gets scope `base` and the change merge date.
4. When the integration record of a change is removed without a change merge, its `change:<name>` entries are removed from the registry, and the log names them.

So an unmerged branch never changes the rules other tickets see. A record created before a merge that never happens stays open and unregistered: it is visible in Beads and has no effect.

Rejected:

- **Creating the record after the merge.** A failing `bd create` after the merge would lose a merged decision, or need a retry queue.
- **Registering at the approval.** An approved ticket can still fail its merge gate.
- **Registering decisions of a change only at the change merge.** Later tickets of the same change would not see the decisions of earlier ones, although their branch contains the earlier ones' code.

### Decision 5: A ticket that only reports a decision is reviewed (REQ-361)

When the result has a checked `decision` and nothing is staged, `commit_all` makes an empty commit (`git commit --allow-empty`) with the usual subject and the decision paragraph in its body. The `no change: already on <base>` close does not apply to a ticket with a decision: it goes to review, or to `merge_or_hold`, like any other ticket, and `merge_into` merges the empty commit.

This is the path of a "Document decision" ticket for a decision without an ADR. Today it appends one line to the decisions file. Now it has a reviewed, merged commit that names the decision.

Rejected:

- **Closing it without review and recording the decision.** An agent's text would become a rule without review.
- **Closing it without review and dropping the decision.** The general answers would never be recorded.

### Decision 6: Supersession is recorded in the registry and mirrored as a link (REQ-362)

At the registration of a decision whose `supersedes` names records, orch checks each again. A record that is no longer registered, or already superseded, is skipped with the log line `decisions <db>: <id> not superseded: <why>`. For each remaining record, orch sets `superseded_by` to the new record's id and runs `bd dep add <new> <old> --type supersedes`. A failing link is logged; the registry entry is already set. A superseded decision is never shown in the prompt part.

Rejected:

- **Reading supersession from Beads links.** An agent could add or remove a link.
- **`bd supersede`.** It closes the old record, which is already closed, and its link direction differs between versions of `bd`.
- **Parsing "supersedes ADR-…" from the text.** Free text is untrusted data.

### Decision 7: The prompt part selects decisions (REQ-363)

`decisions_text(db, ticket)` builds the part for each repo of `_dbs_for(db)` under the same headings as today:

1. every decision without an ADR that is not superseded and has scope `base`;
2. every decision with an ADR, not superseded, scope `base`, with at least one area in the ticket's `area:` labels;
3. every decision with scope `change:<name>`, where `<name>` is the value of the ticket's `change:` label.

Each decision is one line `- <date> [<adr>] <text> (<id>)`, without `[<adr>]` when there is none. `<text>` is the first paragraph of the description (the part before `Source:`), cleaned and cut to 400 characters. Each group is newest first, and the groups come in the order above. The part ends when the next line would pass 6000 characters (`DECISIONS_MAX`); then it adds `- (<n> more decisions left out; orch decisions list --repo <db>)`.

orch reads the records with one `bd list --all --label decision --limit 0 --json` per repo and checks them as in Decision 2. A failing `bd list` leaves the group lines out and adds `- (decision records of <db> not readable)`. The deprecated file (Decision 10) and the pending general answers follow as today. The part's source becomes `project decisions (Beads decision records)`, plus ` and <decisions_file>` while that key is set.

The planner prompts label tickets `area:<name>`, so group 2 reaches the tickets that work on that area. A decision with an ADR and no matching area is still in its ADR, which agents read from `$ADR_DIR`.

Rejected:

- **Cutting the tail, as today.** It shows the newest entries, not the ones that apply, and drops older rules without an ADR.
- **Every decision.** The part would grow with the project's age.
- **Matching by keywords of the ticket text.** It is a guess on untrusted text, and agents cannot see why a decision is missing.

### Decision 8: `orch decisions import`, `list` and `accept` (REQ-364, REQ-365)

Three human commands in a new command group; `orch-agent` gets none of them.

`orch decisions import --repo <db> <path> [--dry-run] [--only <key>]...`

- A file is a decision log. Every line starting with `- ` is one entry: an optional `YYYY-MM-DD `, an optional `[ADR-NNNN] `, then the text. Its key is the ADR id when there is one, else `log:` and the first 12 hex digits of the SHA-256 of the text. Other lines are skipped.
- A directory is an ADR folder. Every `*.md` file whose name starts with a number is one entry. Its key is `ADR-` with the number padded to four digits, its text is the file's first `# ` heading and `see <path>`, and its date is the file's last commit date (else today).
- Each entry becomes a record (Decision 1, source `import <key> from <path>`, cut to 2000 characters) and a registry entry with scope `base`, `source` `import:<key>`, no areas and no `superseded_by`.
- An entry whose key is already registered for the repo is skipped. A second run creates nothing (idempotent). A log entry and an ADR file with the same ADR id are one entry.
- `--dry-run` prints `<key>  <date>  <text cut to 80>` per entry, marks registered ones `(registered)`, and writes nothing. `--only` imports only the given keys and exits 2 for a key that is not in the source.
- A failing `bd` call stops the import with exit 1, naming the key. Entries imported before it stay registered, so a rerun continues.

`orch decisions list --repo <db>` prints one line per registered record: id, date, ADR, scope, state (`ok`, `changed`, `missing`, `superseded by <id>`) and the title.

`orch decisions accept --repo <db> <id>...` registers existing records a human vouches for: each must be of type `decision` and not yet registered, else exit 2 naming it. The digest is taken as it is now, scope `base`, `source` `accept`. This also restores the registry after a lost `state.json`.

The onboarding skill (`beads-orch-b3d`) shows the `--dry-run` output, asks the human which entries are binding, and passes them with `--only`. It never creates a `decisions_file`.

Rejected:

- **A one-off migration script for this repo.** Onboarding needs the same path.
- **An `orch-agent` command.** Agents would register their own rules.
- **Inferring which entries are binding.** Only the human knows.
- **Using the ADR's full text or a parsed summary as the record text.** ADR formats differ; the ADR file stays the document.

### Decision 9: Prompts and the decision-documentation ticket (REQ-366; amends ADR-0014)

- `architect.md` item 4: "**Decision record**: report the decision in one sentence in the result field `decision` (`text`, `adr`, the `areas` it concerns, and `supersedes` with the record ids of decisions it replaces)". The finish example shows the field. `system-architect.md` item 3 says the same for system decisions.
- `proposer.md`, `worker.md` and `system-security-architect.md`: the sequential-id rule no longer names `$DECISIONS`; it keeps `$ADR_DIR` and `$SECURITY_DIR` as far as it names them today.
- `planner.md` and `openspec-input.md`: "Label each ticket `area:<capability or module>` for the area it changes."
- `add_pending_decision`: the ticket text ends "Record it in the result field `decision` of this ticket, with an ADR if it is an architecture decision (a new ADR if it changes an accepted one)." Title, labels, roles and tree are unchanged (ADR-0014 routing unchanged); this text is the amendment of ADR-0014.
- `tests/fakes/agent`: the system and repo architect branches report `decision` instead of writing `decisions.md`.

First lines and the spec-input headings stay unchanged. `$DECISIONS` and `$SYS_DECISIONS` still render, so copied prompts keep working; `orch doctor` already reports a `prompts_dir` copy that differs from the bundled prompt.

### Decision 10: `decisions_file` is deprecated for one release (REQ-366; amends ADR-0058)

- The key still loads. `decisions_text` still adds its last 5000 characters, under `### <label> (decisions_file, deprecated)`.
- `orch doctor` warns per repo that sets it: `decisions_file is deprecated (ADR-0074): import it with orch decisions import --repo <db> <path> and remove the key`.
- `id_scan` is unchanged: it scans the file while the key is set. Once a repo drops the key, ids come from `adr_dir` and `security_dir` only, and a repo with neither gets today's error.
- Both `orch init` templates drop their `decisions_file` lines.
- The docs site drops `/docs/decisions` from the toctree "Ideas and decisions" and excludes `docs/decisions.md` from the build, so the strict build passes while the file exists. The section keeps its name; it still holds the ideas and the ADRs. This is the amendment of ADR-0058.

The key and the placeholders are removed in a later release with a `removed` fragment.

Rejected:

- **Removing the key now.** A workspace that upgrades would lose its decisions from the prompt before it can import them.
- **Writing both the file and records.** Two writers keep the file's conflicts.
- **Changing `id_scan` now.** A repo that sets only `decisions_file` would lose its id source in the same release that deprecates it.

### Invariants

- **No push, tag or branch move beyond `merge_into`.** The empty decision commit is a commit on the ticket's own branch, made where orch commits today, and merged by `merge_into`.
- **Hooks never stop the loop.** Untouched; no hook event is added.
- **Agent output is untrusted data.** The field is checked field by field. The text is cleaned and cut, and reaches only a Beads description, a commit body, a review ticket and the prompt part, never a command or an argument other than the `bd create -d` value. Ids in `supersedes` must be registered. Areas and the ADR id match fixed patterns.
- **`bd memories` stay unreviewed notes.** The part `memory` is unchanged and still says that notes never override decisions.

## Implementation guidance

The tasks of `openspec/changes/decision-records/tasks.md` (2–8) cut this into tickets; each names its tests.

- `src/beads_orch/decisions.py` (new; uses `beads` and `approval.clean`; called by `state`, `kinds`, `gitops`, `cli` and `doctor`, so it does not import them at module level):
  - `DECISIONS_MAX = 6000`; the area pattern `[a-z0-9][a-z0-9-]{0,39}`; the ADR pattern `ADR-[0-9]{4,6}`.
  - `create(db: str, text: str, *, source: str, adr: str | None, areas: list[str], change: str | None) -> tuple[str, str]` (Decision 1; returns `(id, sha)` over the text `bd show --json` returns).
  - `register(s, db, rid, *, sha, date, adr, areas, change, scope, source) -> None`, `registry(s, db) -> dict[str, dict]`, `entry_ok(raw: object) -> dict | None` (Decision 2, field-by-field load).
  - `records(db: str) -> dict[str, dict]` (one `bd list --all --label decision --limit 0 --json`, keyed by id); `state_of(entry: dict, row: dict | None) -> str` (`ok`, `changed`, `missing`, `superseded by <id>`; `changed` logged once per id and process).
  - `check(res: dict, db: str, s: dict) -> dict | None` (Decision 3; raises `ValueError("decision: <reason>")`).
  - `supersede(s, db, new: str, olds: list[str]) -> None` (Decision 6; `bd dep add <new> <old> --type supersedes` as an argument list).
  - `select(entries, rows, *, areas: set[str], change: str | None, limit: int = DECISIONS_MAX) -> list[str]` (Decision 7).
  - `entries(path: Path) -> list[Entry]`, `import_entries(s, db, entries, only, dry_run)`, `accept(s, db, ids)` (Decision 8; ADR date from `git log -1 --format=%cs`, today as fallback).
- `src/beads_orch/state.py`: `load_state` defaults `decisions` to `{}` and drops bad entries; `save_state` merges it per entry; `decisions_text(db, ticket=None)` uses `records` and `select`; the deprecated file tail; the new text of `add_pending_decision`.
- `src/beads_orch/kinds.py` (work path): `check` on a done result before the commit; a `ValueError` fails the attempt; `st["decision"]`; the review ticket line; no `no change` close with a decision.
- `src/beads_orch/gitops.py`: `commit_all(path, subject, body, *, allow_empty: bool = False)`; the `Decision:` paragraph in the commit body; `do_merge` creates the record before `merge_into` (error path `(False, "decision record not created: <Type>", "env")`) and registers, supersedes and closes after it; `_merge_change` moves `change:<name>` entries to `base`; removing an integration record without a change merge removes its entries.
- `src/beads_orch/agents.py`: `ticket_context_parts` passes the ticket; the new source label.
- `src/beads_orch/cli.py`: the group `decisions` (`import`, `list`, `accept`), state lock for writes, exit 2 for a bad key, id or repo and exit 1 for a failing `bd`; no `orch-agent` counterpart.
- `src/beads_orch/doctor.py`: the deprecation warning per repo.
- Bundled prompts, both `orch init` templates, `tests/fakes/agent` (Decision 9 and 10).
- Docs: `docs/architecture.md` (module row of `decisions.py`, the result field, the state map, the security model sentence), `docs/extending.md`, `docs/reference/result-file.md`, `docs/reference/labels.md`, `docs/agents/architect.md`, `docs/index.md`, `docs/conf.py`, one `added` and one `changed` fragment.
- Tests, offline: `tests/unit` (field checks, entry load, selection, import entries, no agent command) and `tests/integration` (records, work results, merges, supersession, prompt part, commands, doctor, templates) with the fake `bd` in temporary git repos; the e2e flow passes unchanged with the fake architects' `decision` field. One unit expectation changes because the spec changes the part's source label.

## Consequences

- New: one result-file field `decision`; one top-level state map `decisions`; the commands `orch decisions import`, `orch decisions list` and `orch decisions accept`; the labels `decision` and `area:<name>`; the use of the Beads issue type `decision` and the dependency type `supersedes`; the module `decisions.py`. No `orch.toml` key, journal field, hook event, kind, placeholder, environment variable or dependency. `decisions_file` is deprecated for one release. `tests/fakes/agent` gains the `decision` field in its architect branches. Not BREAKING: every configuration that loads today still loads, `$DECISIONS` and `$SYS_DECISIONS` still render for copied prompts, and a `decisions_file` is still read.
- Amends ADR-0014 (the text of the decision-documentation ticket; its routing is unchanged) and ADR-0058 (the toctree "Ideas and decisions" no longer lists `docs/decisions.md`, which is excluded from the build).
- **Security.** REQ-357 to REQ-366 (added) cover the flow "result field `decision` → commit body, review ticket, Beads record → prompt part"; the security architect adds its threat-model row and the index lines in a separate ticket. Only registered records whose digest matches reach the prompt as decisions; `orch-agent` gets no decision command; the only new subprocess arguments are `bd create`, `bd list`, `bd close` and `bd dep add` argument lists with checked or orch-built values and the cleaned text as the `-d` value.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | An agent edits a registered record's text with `bd update`. | The digest no longer matches; the record leaves the prompt, the log and `orch decisions list` say `changed`. A human restores the text or runs `orch decisions accept` after checking it. |
  | An agent creates a `decision` issue directly. | It is not registered and never reaches the prompt. |
  | A reviewer misses a bad decision text. | The text is in the review ticket, the commit body and the approval; it gets the same review as a decisions-file line today. |
  | `state.json` is lost. | The records stay in Beads; `orch decisions accept` re-registers them after a human checks them. |
  | `bd list --json` of a real `bd` omits the description. | Every record then reads as changed and the part says so; the Workflow follow-up checks the first prompt after the release. |
  | Planners do not set `area:` labels. | Decisions without an ADR still show; ADR decisions stay in their ADR files. The follow-up checks the labels of the first planned change. |
  | Many decisions without an ADR. | The 6000-character bound and the "left out" line; superseding removes old ones. |
  | A decision of an abandoned change. | Its registry entries are removed with the integration record; the open records stay visible in Beads. |
  | A workspace runs an older orch after the upgrade. | It ignores the state map and the result field; decisions recorded meanwhile are not in its prompts until the upgrade comes back. |

- **Migration:** none is required at upgrade: every configuration loads, `decisions_file` is still read, and older results without `decision` work as before. A workspace migrates when it wants to: `orch decisions import --repo <db> <decisions_file> --dry-run`, then the import, then removing `decisions_file` from `orch.toml`. Rollback reverts the change merge: an older orch ignores the `decisions` map and the result field, and a repo that already removed `decisions_file` has to put the key and its file back to see its decisions again. This repo imports `docs/decisions.md`, removes the key and deletes the file in its Workflow follow-up; until then this ADR's own line is still appended to `docs/decisions.md`.
