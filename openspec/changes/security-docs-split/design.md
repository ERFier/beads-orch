# Design

Amends: ADR-0069 D1 (the requirements file becomes a folder with a register in the folder layout), D4 (the guard reads the register and the files), D5 (the architect prompt names the register and the folder through `$SECURITY_REQS`).

## Context

Facts the design builds on (develop `4e710b15`, 2026-11-13; proposal "Why" has the sizes):
- `docs/security/security-requirements.md` has `# Security requirements`, `## Requirement index` with an intro paragraph, the index table `| ID | class | where |` (620 lines), 59 "Requirement ↔ test mapping" paragraphs and derivation notes, the REQ table `| ID | Requirement | Security test case | Blocks release |` (97 rows), and more derivation notes after it. A row's first cell is `**REQ-<n>**`, often followed by `(<title> — <capability>, <ADR refs>)`. Cases are `(a) …`, `(b) …` inside a cell. 11 rows have `|` inside code spans.
- `tests/unit/test_req_index.py` parses the two tables with `ROW_PATTERN` and `INDEX_PATTERN`; `problems()` resolves `test_req<n>` and `req("REQ-n")` ids, `merged` targets and `spec` capabilities; `misplaced()` fails for REQ lines in the other `*.md` files directly in `docs/security/`.
- Prompts name `security-requirements.md` literally in `tester.md`, `planner.md` and `security-architect.md`. `app/agents.py` renders repo values (`SECURITY_DIR`) into prompts.
- `orch ids REQ-` (`gitops.id_scan`) greps every local head under `security_dir` recursively, so ids in files of a subfolder are found without a change.
- Agents get only the agent channel (`orch-agent ask|backlog|ids|result`, ADR-0119); merges run `git merge` in orch's own checkouts, which honours `.gitattributes`.
- Layers (ADR-0119, ADR-0168): `core` holds pure code without files or processes; `app` holds commands, file access and Feature registrations. `app/agents.py` (1028 lines) and `app/cli/parser.py` (1282 lines) are at their `size-budget.toml` entries.
- The docs site includes `docs/**/*.md`, so every requirement file must be in a toctree (`sphinx -W`).

## Goals / Non-Goals

**Goals:**
- A human reads one requirement in an editor or on GitHub; an agent reads one file or the register, not 500 KB.
- Parallel branches that add requirements or register lines do not conflict.
- "Security only" and the link to a risk are checked, not just stated.
- Repos that keep the single file keep working unchanged.
- The code is generic over an item kind, so `risk-register.md` and a later requirements library (`beads-orch-rd84`) can reuse it.

**Non-Goals:**
- Writing functional behaviour into specs (candidates per capability).
- Splitting the other three security files.
- An `orch-agent` command for requirements.

## Decisions

### Decision 1: A folder with one file per kept requirement; moved ids only in the register

`<security_dir>/requirements/REQ-<n>.md` exists for class `security` and `functional`; `spec`, `merged` and `obsolete` ids are one register line each, without a file. The prose outside the tables moves unchanged to `requirements/notes/history.md`. A later ticket writes its derivation or mapping note to its own file `requirements/notes/<ticket id>.md` instead of appending to a shared file.
Rejected: a file for every id (620 files that say "moved"); keeping one file and only wrapping lines (still one file to load and to conflict in); dropping the notes (the candidate requires keeping them).

### Decision 2: Plain header lines, no front matter

A file is `# REQ-<n>: <title>`, then list lines `- Class: security|functional`, `- Risks: R-<n>[, R-<n>…]`, `- Blocks release: yes|no` and, where known, `- Spec: <capability>[: <requirement>]`, `- Moving: <ticket id>` (functional only), `- ADR: ADR-<n>[, …]`, `- System requirement: SREQ-<n>|none`; then `## Requirement` (prose) and `## Security test cases` (one `- (<letter>) …` item per case). orch reads the header with fixed line patterns.
Rejected: YAML front matter (no YAML parser in the standard library, ADR-0004).

### Decision 3: The register keeps today's index format, is generated, order-insensitive and union-merged

`requirements/README.md` has a fixed head (title, one paragraph, a hidden glob toctree for `REQ-*` and `notes/*`) and the table `| ID | class | where |`. For `security` and `functional` the `where` cell is `[<title>](REQ-<n>.md)`; for moved ids it is today's text. `orch reqs index --write` takes titles and classes from the files and keeps the moved-id lines; it sorts by number. `--check` compares lines per id as sets and prints each missing, extra, differing or duplicate line with the expected text. `.gitattributes` sets `merge=union` for the register. Titles have `|`, backticks of an unclosed span and control characters removed and are cut to 120 characters.
Rejected: a hand-kept register (drifts); a new register format (every existing index line and `INDEX_PATTERN` would change); generating it only in the docs build (agents and GitHub readers would not see it).

### Decision 4: Pure text in `core`, files and commands in `app`

`core/itemdocs.py` holds `ItemKind` (prefix `REQ-`, folder `requirements`, single-file name, header fields, case section) and pure functions over text: parse and render an item file, build and check register lines, split the single file into item texts, check classes and risks against risk-register text. `app/reqs.py` reads and writes files under one security directory, detects the layout and registers the Feature; `app/cli/reqs.py` holds `cmd_reqs` and its `add_parser`, so `parser.py` grows by one call. A later kind (`R-` in `risk-register.md`) is a second `ItemKind`, not a rewrite.
Rejected: one `reqdocs.py` with files and text mixed (cannot sit in `core`, harder to generalise); a dev script in this repo only (other workspaces would have the layout but not the tool).

### Decision 5: The layout is detected per repo, no new key

A repo is in the folder layout when `<security_dir>/requirements/README.md` exists in the repo's checkout that orch reads (the path `orch ids` scans); otherwise in the single-file layout. `$SECURITY_REQS` renders from that. The tester, planner and security-architect prompts use it; `system-security-architect.md` (SREQ file of the system repo) stays.
Rejected: an `orch.toml` key (a second source that can disagree with the files).

### Decision 6: The split is lossless and checked by words

The split reads the index table and the REQ table; a cell ends at a `|` outside a code span. Cases split at `(<letter>) ` only where the letters follow in order from `(a)`, so "case (b) of REQ-49" inside a sentence is no split point. Prose is wrapped at 100 characters on spaces outside code spans and links; a longer span stays on its line. Before writing, it compares per row the words (split on whitespace, without table bars, list markers and the bold markers of the id) with those of the rendered title, sections and `Blocks release` value, and the prose outside the tables with `notes/history.md`; any difference stops it with no file written. The `Risks` header is derived from the risk-register rows that name the id and from `R-` ids in the row.
Rejected: a regex rewrite in place (silent loss on the 11 rows with pipes); hand migration (97 rows, unreviewable).

### Decision 7: Security-only is checked through risks

`itemdocs.check` reports: a `security` file whose `Risks` line names no `R-` id with a row in the risk register; a `functional` file without a `Moving` ticket id; a file whose id is `spec`, `merged` or `obsolete` in the register; a file whose title id differs from its file name. `orch reqs index --check` and this repo's `test_req_index.py` call it.
Rejected: an agent-judged review step (not repeatable); a list of security words (any text can contain them).

### Decision 8: Classification with a human decision, migration after the changes in flight

A `security-arch` ticket proposes a class for each of the 97 rows in `openspec/changes/security-docs-split/classification.md` (outside `docs/security/`, so the guard's `misplaced()` does not read it): id, proposed class, `R-` ids or target, one-line reason. A human task confirms or edits it and confirms that no change in flight still edits `security-requirements.md`. The migration ticket applies it.
Rejected: one agent classifying and applying (97 judgement calls unreviewed); the human classifying from scratch.

### Decision 9: Agents write the register line themselves

Agents cannot run `orch`. In the folder layout the architect writes the file and the register line in the documented format; `orch reqs index --check` (and, in this repo, the unit test) prints the exact expected line when it differs.
Rejected: an `orch-agent reqs` command (widens the agent channel, a contract under ADR-0119 migration rule 6, for a line that is mechanical).

## Invariants

- No push, no branch or tag moves, merges only through `merge_into`: untouched. `orch reqs` writes files only below `<security_dir>` of the given repo or `--dir`, and never commits.
- Agent output is untrusted: requirement files are repo content written by agents. `itemdocs` never executes or follows their text: file names come only from ids matching `REQ-\d+`, links in the register are generated, titles are cleaned, and `show`/`list` print the text with control characters other than newline and tab removed.
- Hooks never stop the loop: no hook event is added.
- Agent channel and result file: unchanged.

## Risks / Trade-offs

- **R-216: a crafted requirement file misleads a reader of the register or the generator** (a title with Markdown, `|` or control characters, or an id that differs from the file name). Mitigation: Decision 3 cleaning, the Decision 7 id check, nothing executed; rating likelihood 2, impact 2. Treatment: Accepted (band).
- **The migration races with changes in flight.** Mitigation: Decision 8; the migration ticket merges its base first and re-runs `orch reqs split --force`. Afterwards the stub holds no table, so `misplaced()` and the index guard fail for a REQ row or index line a late branch writes into it, and that ticket is sent back.
- **Union merge keeps both versions of a changed line.** `--check` reports the duplicate; `--write` resolves it from the file.
- **`agents.py` and `parser.py` are at their size budget.** Per the project decision on size budgets, the tickets raise those two entries to the exact final line count and name the ticket in the reason; the logic lives in the new modules.
- **Functional rows stay until their candidates are done.** They are marked, linked to a ticket and checked.

## Migration Plan

This repo: classification (4.1) → human confirmation and the in-flight check (4.2) → `orch reqs split`, apply classes, `.gitattributes`, guard on the folder (4.3). Other workspaces: nothing changes until they run `orch reqs split`; the guide page and the `changed` fragment describe it.

## Open Questions

None.
