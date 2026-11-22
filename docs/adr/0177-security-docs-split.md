# ADR-0177: Security requirements are kept one per file with a generated register

Status: Accepted · Date: 2026-11-13 · Candidate `beads-orch-0wzw` (partial) · Spec
`openspec/changes/security-docs-split`
Amends: ADR-0069 D1, D4, D5
Supersedes: none

Builds on ADR-0004 (no runtime dependency), ADR-0095 (built-in Features), ADR-0119 and ADR-0168
(layers and the agent channel) and ADR-0174 (ADR threshold) without changing them.

## Context

ADR-0069 D1 moved the repo's security requirements into one requirements file of the security
directory: the requirement index and the REQ table. On 2026-11-13 (develop `4e710b15`) that file
has 499,658 bytes in 1,016 lines; its longest line has 10,688 characters. On 2026-11-01 it had
352,812 bytes: it grew by 147 KB in 12 days. The index has 620 lines (577 `spec`, 24 `merged`,
19 `obsolete`), the REQ table 97 full rows (282 KB), and 165.7 KB is prose outside the two tables,
among them 59 "Requirement ↔ test mapping" paragraphs that each change appends. Each row is one
Markdown table line with every lettered case on it. An agent that needs one requirement loads
500 KB.

- **"Security requirements only" is stated, not checked.** Full rows state functional behaviour:
  REQ-237 (a reason string), REQ-243 (a `bd create` argument list and log text), REQ-248 (label
  sets). Only 10 of the 97 rows name an `R-` id themselves; 89 are named in a row of the risk
  register, 8 in none. No test ties a row to a risk.
- **Every change edits the same file.** Both changes in flight edit it in their first task;
  `container-engine` had base conflicts on about 10 tickets, mostly in the shared security files.
- **Splitting by hand loses text.** 11 of the 97 rows have `|` inside code spans.
- The user asked on 2026-11-01 for one file per requirement with a register for humans and agents,
  and code that keeps it consistent, behind a small interface a later requirements library
  (`beads-orch-rd84`) can generalise; a human confirms the classification of the rows.

This ADR takes `beads-orch-0wzw` in part. Remaining: moving the behaviour of rows classified
`functional` into the specs that should own it (one backlog ticket per capability), and the same
split for the risk register, the threat model and the data-flow diagrams.

It is an ADR under ADR-0174 Decision 1 classes 1, 4 and 5: a new component split over two layers,
a new class of agent-written content orch parses, and a change to ADR-0069 D1, D4 and D5.

Requirements: REQ-754 (one file per requirement), REQ-755 (generated register), REQ-756 (lookup),
REQ-757 (lossless migration), REQ-758 (prompts name the layout), REQ-759 (security only, checked).
Modified: threat-modelling "The requirement table holds security requirements only", "The repo
threat model is kept in four files", "The architect prompt names the model files"; test-harness
"Requirement ids of tests resolve". Risk: R-216.

## Decision

1. **A folder with one file per kept requirement; moved ids only in the register** (amends ADR-0069
   D1). In the folder layout each requirement of class `security` or `functional` is one file in a
   `requirements` folder of the security directory; `spec`, `merged` and `obsolete` ids are one
   register line each, without a file. The prose outside the tables moves unchanged into a history
   note; a later ticket writes its derivation or mapping note to its own note file, not to a shared
   one.
   Rejected: a file for every id (620 files that say "moved"); one file with wrapped lines (still
   one file to load and to conflict in); dropping the notes (the candidate keeps them).
2. **Plain header lines, no front matter.** A file is a title line `# REQ-<n>: <title>`, list lines
   `Class`, `Risks`, `Blocks release` and, where known, `Spec`, `Moving` (functional only), `ADR`,
   `System requirement`; then a "Requirement" section and a "Security test cases" section with one
   item per lettered case. orch reads the header with fixed line patterns.
   Rejected: YAML front matter (no YAML parser in the standard library, ADR-0004).
3. **The register keeps today's index format and is generated, order-insensitive and
   union-merged.** One line `| REQ-<n> | <class> | <where> |` per id; `<where>` links the file for
   `security` and `functional`, and keeps today's text for moved ids. `orch reqs index --write`
   builds it from the files and the moved-id lines, sorted by number; `--check` compares lines per
   id as sets and prints each missing, extra, differing or duplicate line with the expected text.
   Git merges the register with the union driver. Titles lose `|`, backticks of an unclosed span
   and control characters and are cut to 120 characters.
   Rejected: a hand-kept register (drifts); a new register format (every index line and the guard's
   pattern would change); generating it only in the docs build (agents and GitHub readers would not
   see it).
4. **Pure text in `core`, files and commands in `app`.** A `core` component holds an item kind
   (prefix, folder, single-file name, header fields, case section) and pure functions: parse and
   render an item, build and check register lines, split the single file, check classes and risks
   against risk-register text. An `app` component reads and writes files under one security
   directory, detects the layout and registers the built-in Feature `security-requirements`
   (command `orch reqs`: `index`, `show`, `list`, `split`); the CLI layer adds one registration. A
   later kind (`R-`) is a second item kind, not a rewrite.
   Rejected: one module mixing files and text (cannot sit in `core`, harder to generalise); a dev
   script in this repo only (other workspaces would have the layout but not the tool).
5. **The layout is detected per repo, no new key** (amends ADR-0069 D5). A repo is in the folder
   layout when the register exists in the checkout orch reads (the one `orch ids` scans); otherwise
   in the single-file layout. A new prompt variable `$SECURITY_REQS` renders from that and is used by
   the tester, planner and security-architect prompts; in the folder layout the architect writes one
   file and one register line per new requirement, tied to an `R-` id, with its notes in its own
   note file. The system security architect's prompt (the `SREQ-` file) stays.
   Rejected: an `orch.toml` key (a second source that can disagree with the files).
6. **The split is lossless and checked by words.** `orch reqs split` cuts a cell at a `|` outside a
   code span, splits cases at `(<letter>) ` only where letters follow in order from `(a)`, and
   wraps prose at 100 characters outside code spans and links. Before writing it compares the words
   of each row with the rendered item, and the prose outside the tables with the history note; any
   difference stops it with nothing written. It refuses an existing folder without `--force`. The
   `Risks` header comes from the risk-register rows naming the id and from `R-` ids in the row.
   Rejected: a regex rewrite in place (silent loss on the 11 rows with pipes); hand migration (97
   rows, unreviewable).
7. **Security-only is checked through risks** (amends ADR-0069 D4). The check reports a `security`
   file whose `Risks` names no `R-` id with a row in the risk register, a `functional` file without
   a `Moving` ticket, a file for an id that is `spec`, `merged` or `obsolete` in the register, and a
   file whose title id differs from its name. `orch reqs index --check` and this repo's requirement
   guard run it; in the folder layout the guard reads the register and the files.
   Rejected: an agent-judged review step (not repeatable); a list of security words (any text can
   contain them).
8. **Classification with a human decision, migration after the changes in flight.** A security
   architect proposes a class, `R-` ids or target and a one-line reason for each of the 97 rows, in
   the change folder outside the security directory; a human confirms or edits it and confirms that
   no change in flight still edits the requirements file. The migration ticket then applies it.
   Rejected: one agent classifying and applying (97 judgement calls unreviewed); the human
   classifying from scratch.
9. **Agents write the register line themselves.** Agents cannot run `orch`; the architect writes
   the file and the register line in the documented format, and the check prints the exact expected
   line when it differs.
   Rejected: an `orch-agent reqs` command (widens the agent channel, a contract under ADR-0119
   migration rule 6, for a mechanical line).

### Invariants

- No push, no branch or tag moves, merges only through `merge_into`: untouched. `orch reqs` writes
  only below the security directory of the given repo or `--dir`, and never commits.
- Agent output is untrusted: requirement files are agent-written repo content. The component never
  executes or follows their text: file names come only from ids matching `REQ-\d+`, register links
  are generated, titles are cleaned, and `show`/`list` print text without control characters other
  than newline and tab.
- Hooks never stop the loop: no hook event is added. Agent channel and result file: unchanged.
- No new `orch.toml` key, state field, result-file field, `orch-agent` command, label or
  dependency. A repo without the register keeps the single file and every prompt renders as today.

## Consequences and risks

- **R-216: a crafted requirement file misleads a reader of the register or the generator** (a
  title with Markdown, `|` or control characters, or an id that differs from the file name).
  Mitigation: Decision 3 cleaning, the Decision 7 id check, nothing executed. Likelihood 2,
  impact 2; treatment Accepted (band).
- **The migration races with changes in flight.** Decision 8; the migration ticket merges its base
  first and re-runs the split with `--force`. Afterwards the stub holds no table, so the guard fails
  for a REQ row or index line a late branch writes into it, and that ticket is sent back.
- **Union merge keeps both versions of a changed line.** `--check` reports the duplicate; `--write`
  resolves it from the file.
- **Two app modules are at their size budget.** Their entries rise to the exact final line count
  with the ticket named in the reason; the logic lives in the new components.
- **Functional rows stay until their candidates are done.** They are marked, linked to a ticket and
  checked.
- Positive: a human or agent reads one requirement or the register instead of 500 KB; parallel
  branches that add requirements do not conflict; the link of each security requirement to a risk
  is checked.

### Migration plan

This repo: classification → human confirmation and the in-flight check → `orch reqs split`, apply
the classes, union merge for the register, the guard on the folder. Other workspaces: nothing
changes until they run `orch reqs split`; the guide page and a `changed` fragment describe it.
Rollback: revert the change merge; the single file returns and prompts render as before.

## Implementation notes (2026-11-13)

- Files: `docs/security/requirements/REQ-<n>.md`, register `docs/security/requirements/README.md`
  (fixed head with a hidden glob toctree for `REQ-*` and `notes/*`), notes
  `requirements/notes/history.md` and `requirements/notes/<ticket id>.md`, a stub
  `docs/security/security-requirements.md`, `.gitattributes` (`merge=union` for the register); the
  risk register is `docs/security/risk-register.md`.
- Modules: `src/beads_orch/core/itemdocs.py` (`ItemKind`, parse/render, register build/check,
  split, `check`), `src/beads_orch/app/reqs.py` (files, layout, Feature), `src/beads_orch/app/cli/reqs.py`
  (`cmd_reqs`, `add_parser`), one call in `app/cli/parser.py`, `$SECURITY_REQS` in `app/agents.py`;
  `size-budget.toml` entries of the last two raised to their exact final counts.
- Prompts: `tester.md`, `planner.md`, `security-architect.md` (first lines unchanged);
  `system-security-architect.md` and `tests/fakes/agent` unchanged.
- Guard: `tests/unit/test_req_index.py` calls `itemdocs.check` in the folder layout; the docstrings
  of `tests/e2e/test_req_plan_coverage.py` and `tests/e2e/test_req106_foreign_ancestry.py` follow.
- Classification: `openspec/changes/security-docs-split/classification.md` (outside
  `docs/security/`, so `misplaced()` does not read it).
- Docs: `docs/guide/how/security-requirements.md`, `docs/architecture.md`, `docs/extending.md`,
  `docs/reference/prompts.md`, `docs/index.md`; `added` and `changed` fragments.
- ADR-0177 Decision 6's "Blocks release value" is the verbatim cell kept as the last Requirement paragraph; the derived header is checked against that cell's first word.
