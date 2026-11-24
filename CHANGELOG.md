# Changelog

All notable changes to beads-orch. The format follows [Keep a Changelog](https://keepachangelog.com/), versions follow [Semantic Versioning](https://semver.org/). Entries are assembled from `changelog.d/` at release time.

## [Unreleased]

<!-- towncrier release notes start -->

## [0.73.0] - 2026-11-24

### Changed

- The `## Gate command` section of agent prompts shows the command without the `TEST:` prefix, and the bundled prompts speak of "the gate command"; customised prompts should take over the new wording.
- When orch cannot store a ticket's gate command in the Beads metadata key `test`, it holds the ticket `needs-human` with the reason instead of writing a `TEST:` line into the description.

### Fixed

- A gate that `gate_rules` narrowed is admitted on the estimate of its own earlier runs and takes no `max_gates` slot when that history is small; without history a rule declared `light = true` is admitted at 256 MB / 0.5 core without a slot, any other rule like a full gate.
- A run that ends without a result (question, quota, crash) now commits its edits on the ticket branch as 'Work in progress on <id>', so the next dispatch is no longer deferred for a dirty worktree.
- A ticket its change cannot take (finished, blocked or with an unresolvable parent chain) now asks one question and waits for a human instead of looping.
- A ticket moved under a change epic with `bd update --parent` is now based on and merged into the change's integration branch.
- A ticket moved under a change epic with `bd update --parent`, or carrying the change's `change:` label, is now treated as a member of that change: it is based on and merged into the integration branch, and a ticket its change cannot take gets one question and needs-human instead of a loop.
- Security-review and fix ticket texts of a change now replace control characters in names and titles with `?`.

### Removed

- A `TEST:` line in a ticket description is no longer read as the ticket's gate command; set it with `bd update <id> --set-metadata test=<command>` (ADR-0181).


## [0.72.1] - 2026-11-23

### Fixed

- Integration branches now follow the base branch when it moves: orch syncs it into every open change on the next loop pass, so a change whose members are all blocked no longer falls behind and surfaces a conflict early.


## [0.72.0] - 2026-11-22

### Added

- `orch reqs` (`index`, `show`, `list`, `split`) reads, checks and splits the security requirements, which can now be kept one file per requirement in a `requirements` folder with a generated register. The prompt variable `$SECURITY_REQS` names the files in the layout the repo uses.

### Changed

- This repo keeps one file per security requirement in `docs/security/requirements/`, and the bundled prompts and the agent docs name the layout in use (the folder or the single file) instead of always naming `security-requirements.md`.

### Fixed

- A change member sent back for a merge conflict with its integration branch is rerun again: the conflict is left in its worktree for the agent to resolve instead of deferring the run.
- A process outside the measured process group is no longer counted in the memory sample when it leaves the group between two reads of `/proc`.
- A replan-created ticket inside a change now gets the normal review like the other members, and the change security review covers it, instead of getting its own per-ticket security review.
- A requirement row that no risk names now splits into a file without a Risks line instead of failing.
- Orch makes far fewer `bd show` calls per loop pass: the members of an open change are read with one call instead of one per member.
- Peak memory sampling of an agent or gate run no longer counts an unrelated process group that reuses the process group id after the run's leader was reaped.
- The gate hang watch now also stops a gate that writes nothing and uses under 25 % of one CPU for `gate_hang_idle_s`.


## [0.71.1] - 2026-11-21

### Fixed

- A rerun of a change member now syncs the base branch into the change's integration branch even when the member's worktree already exists, and brings that worktree up to the integration branch by fast-forward or merge; a worktree with uncommitted or conflicting work defers the rerun and keeps its work.
- A second restart-self request collected in the same pass is now cancelled or held with the first instead of being dropped with its pending restart mark.
- Release-pipeline `command:` steps such as the install no longer wait for gate CPU capacity: they use their own past run times, or a small fixed need, instead of the gate estimate.
- When several self-restart requests are collected in one pass and the re-exec fails, all of them now end held with the same "restart failed" reason, even if a stop arrives meanwhile.
- When two pipelines request a restart in the same pass and the restart does not happen (a stop request, or `exec` fails), both runs are now recovered together instead of one being held and the other cancelled.


## [0.71.0] - 2026-11-21

### Added

- Repos can gate standalone ticket merges with `standalone_test_command`, backed by a full base-branch gate every `base_gate_every` merges; attempt gates now receive `ORCH_GATE_CHANGED`.

### Changed

- Changed: an attempt gate pass is no longer reused as the full merge gate; the merge gate runs.

### Fixed

- A base gate no longer reruns on every loop pass after the base branch was rewritten or its counter section was malformed.
- A docs-only merge gate chosen by a gate rule no longer resets the base-gate count.
- A limit-stop triage that escalates to the human now keeps its whole reason, with the options the human must choose between, in a needs-human comment on the ticket and in the answer shown by `orch questions --triaged`; only the one-line log is still cut.
- A ticket that waited on a question no longer restarts its agent every minute when the question's own ticket was closed without an answer (for example merged as code): orch now withdraws such a question and logs it once.
- Escalating a question whose answer ticket still carries role labels now removes every `role:*` label from that ticket before it is reopened with `answer:human`. If the ticket cannot be read or is not found, or a label cannot be removed, the escalation fails with an error before the question is escalated, the ticket is reopened or anybody is notified. Role labels removed before a failing removal may already be gone, and a retry completes the escalation, so a reopened question never keeps a working role.
- Question tickets no longer inherit the labels of their role-labelled epic; they carry only the labels orch gives them.
- The base gate now ignores a stored baseline commit that is not a full object id, and `git diff` for changed paths ends options before the revision.
- The dispatcher no longer runs an implementation or test role on a ticket labelled `question`; answer roles still pick such tickets up.
- `orch doctor --gate` now runs `gate_setup` in a temporary detached checkout of the base branch instead of an empty directory, so a setup that installs dependencies (`npm ci`, `poetry install`, `go mod download`) no longer fails falsely; a failing setup shows the tail of its output and the directory it ran in.

### Security

- The bug a failed base gate files lists failing tests and counted tickets only inside an escaped JSON block, so no id can become a gate command line.


## [0.70.0] - 2026-11-21

### Added

- An opt-in per-repo key `gate_trend_pct` files the gate-debt candidate when the median full merge gate rises more than that percentage over the previous window, and the candidate's data carries the trend.

### Changed

- The architecture guide now states that every work attempt, a retry after needs-human included, first merges the current base into the ticket branch, and that a worktree with uncommitted tracked leftovers skips that merge.

### Fixed

- A merged or closed unit no longer logs 'approval removed, no longer ready to merge' after its merge; the line stays for a unit that lost its ready state while still open.
- A pending `restart-self` now says so: the pipeline logs once what the restart waits for, and `orch status` shows `<db>: restart pending since <time>, running <old>, installed <new>`.
  While a restart is pending no job of any kind starts, a merge queue stops before its next row, and a refused ticket is logged as `dispatch: a ticket not started: restart-self pending ...` instead of `starting work again`.
  The steps after `restart-self` run only in the restarted process, and a restart collected while other jobs still run (in the final drain, at idle, or with `max_parallel = 1`) runs before the loop waits again or exits.
- A replan of a ticket without a change label, whose parent is an epic, can now make it wait for an open sibling under that epic.


## [0.69.0] - 2026-11-20

### Fixed

- A change merge and the release merges no longer carry a `Reviewed-by:` trailer, even when the epic's record names a review tool with a coauthor; only ticket merges keep their trailer (ADR-0027, REQ-166).
- A release flag (`orch release after <ticket>`) set while the ticket's merge job is already running now starts a release after the merge; the merge no longer relies on a ticket row read before the job started.
  A failed read after the close is retried and still starts the flagged release.
- Agent channel no longer reads machine.toml: a broken machine file cannot make `orch-agent` fail (ADR-0045).
- Planning no longer adds a cross-change wait that would close a dependency cycle or make the change that started first wait for a later one; it logs both tickets, the shared path and the existing chain.
  orch now raises a "no work can start: dependency cycle" alarm and sets `needs-human` when the open tickets of in-flight changes are all blocked and nothing runs for 10 minutes.
- The archive step of a change now merges the base branch into the change branch first, so a fix made on the base after the change finished reaches the archive; a base conflict is handled like one in a ticket merge.

### Removed

- The deprecated `repos.<db>.decisions_file` key and the prompt placeholders `$DECISIONS` and `$SYS_DECISIONS` are removed (ADR-0074); `orch ids` no longer counts the file, and `orch doctor` tells a workspace that still sets the key to run `orch decisions import --repo <db> <path>` and delete it.


## [0.68.0] - 2026-11-13

### Fixed

- A plan or replan run that ends without a result file is now retried within the attempt budget like a work run, and the needs-human cause then names "no result file" and the agent's last output line instead of "-".

### Removed

- orch spec-constitution was removed; use orch spec-context --format speckit. The generated Spec Kit constitution's header comment now names `orch spec-context --format speckit`.


## [0.67.0] - 2026-11-13

### Changed

- Code reviews may report an optional per-item checklist and mark late findings; `orch metrics` shows findings and late findings per reviewer tool.
- From round 2 on, a code review gets the previous round's findings as data; security reviews stay round-independent.

### Fixed

- A planned ticket waits only for the open ticket of another in-flight change that shares a path with it, not for the whole change; shared registry files (such as `docs/adr/index.md` or `size-budget.toml`) no longer create a wait unless a `Files` entry marks them moved, split, deleted or rewritten.


## [0.66.0] - 2026-11-13

### Added

- A boundary budget with a private-name ratchet gate test and the opt-in `boundary-debt` detector (`boundary_budget`, `boundary_debt_target`) that files a candidate when private cross-module names exceed a target.
- A path registry with a gate ratchet for single code paths and the opt-in `path-debt` detector (`path_registry`, `path_debt_target`).
- Size budgets with a ratchet gate test and the opt-in `size-debt` detector (`size_budget`, `size_debt_target`) that files a candidate when oversized files exceed a target.

### Changed

- The bundled architect, system-architect, planner and proposer prompts, the OpenSpec and Spec Kit input fragments and the constitution template ask for an ADR only for a decision that outlives its change: structure, a dependency, an incompatible contract change, the security model, or a change to an accepted ADR (ADR-0174). An additive configuration key or result field no longer gets its own `arch` ticket. ADRs keep implementation guidance in a dated `Implementation notes` section, name what they change in `Amends:` and `Supersedes:` lines, and accepted ADRs are no longer edited in place.

### Fixed

- A ticket that a running plan or replan creates no longer starts before orch applied the run's result (dependencies, test commands, labels); `orch queue --all` shows it as `plan-running`.
- The change pipeline no longer skips a batch forever as "already proposed" after its earlier change merged while one of its candidates stayed open; the batch can be proposed again.
- The gate hang watch no longer reads a busy gate as hung when its final check runs after the gate has exited.
- `orch status` marks jobs parked while they wait for gate capacity and counts them apart from the jobs that take a slot, so the Jobs heading no longer suggests that max_parallel is exceeded.


## [0.65.0] - 2026-11-12

### Changed

- Plugins import orch's modules from their new layer packages (ADR-0168, phase 2). The old paths are gone; there is no compatibility layer. Change the imports of a plugin:

  - `beads_orch.hooks`, `beads_orch.config`, `beads_orch.secrets`, `beads_orch.util`, `beads_orch.journal` → `beads_orch.platform.<name>` (for example `from beads_orch.platform import hooks`).
  - `beads_orch.strategies` (`Strategy`), `beads_orch.gatebackends` (`LocalBackend`, `RemoteBackend`), `beads_orch.notify` → `beads_orch.adapters.<name>`.
  - `beads_orch.reviewreq` (`Provider`, `http_json`) → `beads_orch.adapters.reviewreq`.
  - `beads_orch.beads` (`bd_close` and the other `bd` wrappers) → `beads_orch.adapters.beads.bd`.
  - `beads_orch.agents` → `beads_orch.app.agents` (`run_agent`, prompts, ticket context) and `beads_orch.adapters.agents` (the process side of a run); `beads_orch.agentcli` → `beads_orch.app.cli.agent`.
  - `beads_orch.doctor` (custom checks: `register`, `Check`, `Result`) → `beads_orch.app.doctor`; `beads_orch.approval`, `candidates`, `archive`, `pool`, `preflight`, `graph` → `beads_orch.app.<name>`; `beads_orch.progress` → `beads_orch.platform.progress`.
  - `beads_orch.kinds` → the package `beads_orch.app.kinds`, one module per kind; shared helpers such as `needs_human` are in `beads_orch.app.kinds.common`.
  - `beads_orch.pipeline` (step plugins: `Outcome`, `StepContext`) → `beads_orch.app.pipeline.run`; the built-in steps are in `beads_orch.app.pipeline.human`, `.release` and `.propose`.
  - `beads_orch.loop` → the package `beads_orch.app.loop` (`run.run` is the loop).
  - `beads_orch.cli` → the package `beads_orch.app.cli` (one module per command group); the `orch` script runs `beads_orch.app.cli.main:main`, and `orch-agent` runs `beads_orch.app.cli.agent`. Reinstall orch (`pip install -e .`) so the `orch` script points at the new entry point.
  - `beads_orch.gitops` → `beads_orch.app.gitops` (holds, merges, `needs_human`) and `beads_orch.adapters.git.ops` (git mechanics such as `push_review_branch`).

  docs/extending.md shows the new imports. orch.toml and the result file do not change.


## [0.64.0] - 2026-11-10

### Added

- orch can file a periodic, human-approved architecture review of a repo that proposes updates to the target document and files structural-debt candidates; configure it with `[repos.<db>.architecture_review]`.
- orch keeps one registry of debt detectors (gate debt, flaky debt and test debt) that files every debt ticket through one path, with a cap per check and a line in the run journal per filing; `orch metrics --debt` shows the filed and reused debt per repo and detector.

### Changed

- Changes with an integration branch and a security-sensitive ticket get one security review of the whole change before their archive and change merge; their tickets get their normal review.
- Gate debt now files a P1 `openspec-candidate` with the label `gate-debt`, a target, a diagnosis and a scope, instead of a `role:` ticket at priority 2; `gate_debt_role` is ignored and `orch doctor` warns when a repo sets it; test-debt candidates get priority 1 unless the propagated priority is higher.

### Fixed

- The gate of an expedited ticket or change now goes before other waiting gates (after a release gate) instead of waiting behind every earlier-started gate; the log says "gate of <id> goes first (expedited)".

### Security

- Security: Every change with an integration branch now gets the change security review, so removing the security-sensitive label can no longer skip it.


## [0.63.1] - 2026-11-10

### Fixed

- A change merge now waits, with a reason, while the change folder is still on the integration branch and no archive ticket exists, so a change is no longer merged unarchived.
- A drain no longer holds the replanned ticket that finishes an in-flight mini change, so the drain can complete.
- A unit that merges `develop` into a change's integration branch is no longer held with "foreign commits from <branch>" just because another open branch merged the same `develop` commits.


## [0.63.0] - 2026-11-09

### Changed

- The default `validate_command` of the change pipeline is now `openspec validate {change} --type change --strict`, so a change whose name equals an existing spec folder validates. Workspaces with their own `validate_command` are not affected.

### Fixed

- A new change that reuses the folder name of an archived change now starts a fresh change record instead of inheriting the old one, so it counts as in flight, is planned as a new plan and is checked against its own tasks only.
- A plan that is not an OpenSpec change and files several tickets below one epic (such as a security mitigation plan) now builds them on one integration branch and merges into the base once, instead of merging each ticket into the base on its own.
- A planned ticket now also waits for an in-flight change that already rewrote its files on the change's integration branch, even when the change's own tickets for them are closed.
- A pre-existing threat found by a security review now gets one epic with the threat-model ticket, the planning ticket and the planned tickets below it, linked `discovered-from` the review, so `orch status` and `orch graph` show the whole chain.
- A ticket a plan creates now waits for the epic of an in-flight change whose open tickets declare the same files in their `Files:` section; orch adds the dependency itself and logs it.
- Gates that wait for capacity behind the first gate of their target branch now count against `wip_limit`, and while the limit is reached no further agent run of an already started change starts either, so agents stop outrunning merges. `orch status` and the `new work waits` log line show the counted gate waits per target.

### Security

- Security: orch starts no review of a branch that carries another open ticket's unmerged commits and asks a human instead.
- orch no longer commits a work run whose pending merge names a commit outside the base branch; the attempt fails instead.
- orch refuses to merge a branch that carries another open ticket's unmerged commits and asks a human instead.


## [0.62.0] - 2026-11-09

### Changed

- orch's flow engine now drives changes, bug batches, mini changes and archives; `orch flow show` has an `archive` level and no `decisions` node, and `change-merge` goes to `done` into base. The archive validation runs before the link rewrite, and a refused change-level transition holds the change's epic.


## [0.61.0] - 2026-11-09

### Added

- The new optional `[repos.<db>] fix_command` runs a formatter or autofix in the ticket's worktree before orch commits an agent's work, and its changes become part of that commit. A failing fix command is logged, and the attempt gate still decides. `orch doctor --gate` probes the command.

### Changed

- A base conflict now counts against the new `[general] max_conflict_sendbacks` (default 3) instead of `max_sendbacks`, which keeps red or timed-out merge gates. Releasing a ticket from `needs-human` renews a used-up send-back budget. `orch status` shows both counters.

### Fixed

- A candidate that `close-candidates` kept open as partly covered is ranked again; only a candidate whose change has not yet passed `close-candidates` is left out of a ranking.


## [0.60.0] - 2026-11-08

### Added

- `orch doctor` now warns (never fails) when the bundled `orch-*` skills are not installed for interactive agents, or differ from this orch version, and names the fix `orch skills install --target claude --dir ~`.

### Changed

- A `release` step after `propose` in `[repos.<db>.pipeline] steps` is refused at load; move it before `propose` or to `[repos.<db>.release]` (ADR-0151).
- A ticket whose `escalate_to` chain is cyclic now stops at `needs-human` after as many escalations as there are roles, instead of escalating without end.
- Release merges and resolution merges run through the one merge service; a merge interrupted by a stop or a failed close is finished at the next start or pass from its saved step.
- The flow engine now drives every ticket and review transition; `orch flow show` has a `review` level and the new edges, refused transitions hold the unit for a human, and a cyclic `escalate_to` chain now stops at `needs-human`.
- The planner aims for the smallest-scope role again, and the bundled `impl-simple` description and ticket format ask for the files and functions to change by name instead of pasted code. A workspace's own description is kept.

### Fixed

- A change recorded as merged no longer has a missing merge step re-derived by the ready check; only the merge service writes steps.
- A directory, symbolic link or submodule named `proposal.md` or `spec.md` no longer counts as a coverage declaration: the merge gate stops the proposal, and close-candidates closes nothing.
- A negative stored escalation count now counts as the limit, so a cyclic escalation chain still stops at needs-human.
- Fixed a test-only leak: the dedup cache of the Beads state mirror outlived a test, so a later test could miss the ticket's metadata; `fire()` itself saves its transition before it returns.
- The flow shadow no longer reports `out-of-step` drift for the merge of a ticket approved with `orch approve`.
- The merge-step recovery now drops and logs a step of a repo that is no longer configured, and a `state.json` entry stored under a key other than its unit, instead of keeping them and logging an error at every pass.
- The security risk register has its R-206 row (gate hang stop and forged gate phases, ADR-0108) again; a merge had dropped it.

### Removed

- `[repos.<db>.pipeline] propose_early` is refused at load; delete it from `orch.toml` (ADR-0151).


## [0.59.0] - 2026-11-08

### Added

- A candidate's release flag now reaches the change ticket and a bug's the bug batch epic; change tickets take their candidates' best priority and pass it on to their tickets, and test-debt and resolution tickets follow a rising change priority.

### Changed

- A waiting release gate now starts before other gates, and other gates wait with `waiting for release gate` while it waits for gate room.
- `orch graph` renders from the one read model of `orch status`, `pending` and `queue`; a ticket below a running ticket no longer gets a `queue` position, as in `orch queue`.

### Fixed

- A run that wrote a done result and then hit the provider's usage or network limit (exit status 1) is now processed as a success, and the provider pause is still recorded, instead of being held as failed.
- The flow shadow no longer reports `out-of-step` drift for an attempt that fails before the gate or for a retry.
- The flow shadow no longer reports a false out-of-step drift when a ticket is dispatched again after a red gate led to an escalation or a replan.
- `orch graph` no longer draws every ready-to-merge ticket as waiting for approval; a change member that merges into its change branch stands at `merge`, one that needs a human at `human-approval`.


## [0.58.0] - 2026-11-07

### Added

- orch runs the ticket flow through a flow engine in shadow mode, and `orch flow drift` reports where the flow definition and the code differ.

### Fixed

- The flow shadow no longer reports drift when a ticket is dispatched again after a red gate or requested changes.
- orch ready queue: `bd ready` returns at most 100 rows by default, so orch never dispatched tickets past row 100; ready() now asks for all rows.


## [0.57.0] - 2026-11-07

### Added

- Explained in the user guide how the context window of each tool (`tools.*.context_tokens`) sets the start budget of a run, what is cut first and what never is, how to check the budget with `orch prompts show`, and when to raise `general.prompt_share_pct`. The argument-size ceiling is described as decided in ADR-0107 and not yet built.
- `orch drain` and `orch undrain` finish started work and start nothing new.

### Changed

- One admission manager now decides every work limit. A ticket with two waiting reasons can now be listed with `change-slot` in `orch queue --all`.
- Questions and work packages are read and written through typed records, and question routing is one service with today's rules. Question files gain `version` and `schema` and are written atomically under the state lock, and an unreadable question file is now logged. `orch-agent` and the hook payloads are unchanged.

### Fixed

- Fixed `orch pending` starting a `bd ready` call and the repo lookups behind it; it now reads only the facts it shows.
- Fixed a flaky test that failed when the gate's journal line carried the optional `idle_max_s` field.
- The prompt budget of every tool that passes the prompt as one command-line argument is now capped at 120 000 bytes, so a tool with a very large `context_tokens` no longer fails at the operating system's argument limit; a ticket too large for it stops as needs-human with a reason.


## [0.56.0] - 2026-11-06

### Changed

- Change merges, bug batch merges and mini changes run through the one merge service; a change whose close failed after its merge now gets its merge events and loses its integration branch at the next pass.
- Pipeline, release, request, trigger and ranking state in `state.json` is read and written through typed records with explicit states. Entries gain `record_version`, and unknown fields are now kept. `StepContext.record` is new, and a plugin's write to `ctx.entry` is no longer stored.

### Fixed

- Follow-up tickets of changes released before an upgrade now get their release version after the upgrade, instead of staying "(unreleased)".


## [0.55.0] - 2026-11-06

### Changed

- Change, bug-batch and mini-change state in `state.json` is read and written through typed records with explicit states; each written entry gains `version` and `schema`, which an older orch keeps.
- Plugin hooks `merged` and `closed_unchanged` are delivered through a persisted outbox (the new `outbox` section of `state.json`), at most once, and a hook that was pending when orch stopped runs at the next start.
- Ticket and review state in `state.json` is read and written through typed, versioned records; each written ticket entry gains `version` and `schema`, which an older orch keeps.
- Ticket merges run through one merge service; ticket events are numbered by the ticket record, and a merged ticket gets the history line `Merged into <target> at <commit>`.
- Workflow follow-ups are filed at the change merge and retried each pass instead of holding the pipeline run, and release triggers of flagged change tickets are written after the close.
- `orch status`, `orch pending` and `orch queue` render from one read model, and `Changes:` now lists every change unit that `Changes in flight:` names, with `not planned yet` or `-` in the branch column.

### Fixed

- A codex run whose output ends with the workspace out-of-credits message now pauses the openai provider as a quota stop, also when codex writes its transcript to stderr or prints exec output and a token count before the message.
- A held change pipeline whose proposal ticket was closed without a merge can be continued with `orch pipeline skip propose`: the skip drops that proposal and its batch, so the next run can choose another batch.
- A member merge into a change's integration branch no longer holds the base branch's key, so a ready merge into the base branch is no longer starved while changes are in flight.
- A merge queue job that waits for a held key is now logged once and shown as `Merge waiting: ...` in `orch status` and `orch queue --all`.
- A replan mini change whose replanned ticket was merged into the base branch now ends as merged and deletes its fix/replan branch, instead of logging that the ticket closed without a merge and keeping the branch.
- A second new ticket no longer starts in the pass right after a new-work start when the first job has not yet recorded itself, so `wip_limit` holds under load.
- The final candidate ranking keeps every candidate's full title: recently closed tickets, recent changes and the previous ranking are cut first, so the ranker no longer ranks ids with empty titles when many candidates are open.


## [0.54.1] - 2026-11-06

### Fixed

- A change whose merge waits for its base-conflict resolution ticket no longer blocks that ticket from starting, and `orch queue --all` lists a ticket that waits for the running job of an ancestor ticket as `ancestor-running` instead of showing it as next.
- A rerun of a flaky gate that does not finish within a bound of its usual duration (at least 60 s, twice the estimate) is now stopped as hung and counted as a failed gate, so it no longer holds up a release's install step.
- The candidate ranking no longer ranks bare ids when many candidates are open: a shortlist step picks at most 20 and the final ranker reads their full titles and goals, with pinned candidates first and blocked ones left out of the final step.


## [0.54.0] - 2026-11-05

### Added

- Groundwork for the architecture rework (ADR-0119): `docs/architecture-target.md` describes the target layers, vocabulary and migration rules. New packages `core`, `ports`, `services`, `store`, `adapters` and `app` hold the shared types (units, events, port Protocols). A gate test enforces the import boundaries between layers, and a parity matrix of strict xfails tracks the promises still open. No behaviour changes.

### Fixed

- A base conflict on a change whose epic carries `ready-to-merge` no longer gives its resolution ticket that label, so orch no longer merges an empty resolution branch without an agent. When a resolution ticket is merged but leaves the base out while the base has not moved, the change goes to the human instead of getting another resolution ticket.
- Trimmed candidate summaries no longer cut the database name: orch reads each candidate's database from its own rows, so a ranking keeps the full database of every candidate and the pipeline no longer skips every batch as being in other repositories.


## [0.53.0] - 2026-11-05

### Added

- With `[repos.<db>] flaky_debt_threshold`, orch files one priority 1 ticket `Fix flaky test <test>` (label `flaky-debt`, role `flaky_debt_role`) when a test passed only on its gate rerun that many times within `flaky_debt_window_days`, and sends the notification `flaky-debt`. Flaky rerun lines in the journal name their tests in `flaky_tests`.

### Changed

- A `release` step after `propose` in `[repos.<db>.pipeline] steps` now warns and is skipped in runs without a change merge (`run <run> skips release: no change merge in this run`); move it before `propose` or use `[repos.<db>.release]`.
- A run proposes only into a free change slot: with `max_changes` changes in flight it skips `propose` through `plan` (`run <run> skips propose: <n> of <max> changes in flight (<names>)`). Early runs are now runs for a free slot (`run <run> started for a free change slot: ...`, `run <run> for a free slot ended: change <name> finished first`, `orch pipeline` shows `run <run> for a free slot, started <time>`). The load errors are now `max_changes needs a plan step` and `max_changes needs integration_branches = true in [repos.<db>]`.

### Removed

- `[repos.<db>.pipeline] propose_early` is ignored with a warning; remove it from `orch.toml`. A later release refuses it (ADR-0118).


## [0.52.0] - 2026-11-05

### Added

- `[repos.<db>.bd_gc] every_h` lets orch run `bd gc --skip-decay` on a schedule; `orch doctor` reports the Beads store size (`bd-store`); the journal records each collection (`bd-gc`) and orch's own `bd` calls per hour (`bd-calls`).

### Changed

- The ticket being merged no longer counts toward `wip_limit`. The hold line, `orch status` and `orch queue --all` now say `in review` and `queued for merge` instead of `in review or merge`.
- Within one loop pass, orch reuses the output of a `bd show`, `bd list` or `bd ready` it already ran, until it writes to that database.
- `max_changes` now counts every unit with its own merge, bug batches and mini changes included. A free change slot goes to the most urgent waiting unit by priority; mini changes and expedited units go over the limit instead of waiting.


## [0.51.1] - 2026-11-05

### Fixed

- A flagged change epic (`release_after_merge`) merged through its integration branch now requests a release, as a flagged ticket merged directly already does.
- Archiving an OpenSpec change now points links from docs to its delta spec at the living spec, and other links into the change at the archive folder, so docs pages no longer break when the change is archived.


## [0.51.0] - 2026-11-05

### Added

- Gates can mark phases by appending `begin <name>` lines to `$ORCH_GATE_PHASES`; gate journal lines record `phases` and `idle_max_s`, `orch metrics` shows a gate-phase table (`metrics-phases.csv`), and gate-debt tickets carry the phase medians. `[general] gate_hang_idle_s` and `gate_hang_factor` configure the hang check.
- `[tools.<name>] context_tokens`, `[general] prompt_share_pct` and `[repos.<db>.prompt_caps]` set a start-prompt budget per run; `orch prompts show` shows part sizes, cuts and the budget; agent journal lines record the start prompt size.

### Changed

- A local gate whose process group uses no CPU for `gate_hang_idle_s` (default 600 s) after `gate_hang_factor` times its usual duration is stopped as hung instead of running until `timeout_s`; its journal line keeps outcome `timeout` and adds `hang`. Set `gate_hang_idle_s = 0` for the old behaviour.
- Agent prompts are cut to a budget derived from the tool's context window, with a marker per cut part. A ticket whose core does not fit any tool of its role goes to needs-human before the start. The flaky-test ticket's notes are rewritten as a per-test summary.
- The README now names the review-branch push exception (ADR-0090) and advises a credential scoped to the review project, and it names the ticket's gate command (metadata key `test`, else the first `TEST:` line) as the accepted shell-command risk.

### Fixed

- A merge that was waiting for approval before a summary role was configured, or while its provider was paused, now gets its review summary at a later loop pass (once the role exists, or once the provider is unpaused), and `orch pending` no longer reports "no summary role configured" once a summary role exists.
- A release branch defined only in `[repos.<db>.release]` is now protected like one from the change pipeline: review requests never push it and `release_movable` accepts it.
- A replanned bug-batch member's sub-tickets now build on and merge into the bug batch's integration branch instead of the base branch.
- A review request whose approval read-back fails now notifies once, not at every pass, and a listed approver's change request after a recorded approval shows in `orch pending`.
- A send-back whose failing tests (outside the ticket's files) also fail on the target branch holds the ticket until the target changes instead of spending attempts.
- A test id with a line break can no longer forge an entry in the flaky-tests summary; line breaks in ids become spaces.
- An attempt-limit stop now gives the triager the latest send-back findings, the ticket's Files and Do-not sections, and whether the failing tests lie in the ticket's files.
- An expedited batch now starts its proposal run at once instead of holding at propose behind the parked batch.
- An unknown review provider named in `[repos.<db>.review_requests]` now makes `orch run` exit 2 with the error on stderr, before anything is written to Beads, as the spec requires; it used to exit 1.
- Archive tickets, the test-debt ticket and base-conflict resolution tickets now take the priority of their change (the epic's, or the highest among its tickets; 0 while the change is expedited) instead of a fixed priority, and an open archive ticket is raised when the change's priority rises, so a finished change no longer waits behind unrelated work.
- Attempt-limit triage now receives the send-back reason, and a send-back whose failing tests are also red on the target branch no longer spends attempts.
- Codex out-of-credits is now recognised as a provider quota stop even when hook trace lines surround it, so reviews no longer fail as attempts.
- Forged or corrupt live-activity data can no longer crash or flood `orch status`: activity rows nested deeper than 5000 levels are skipped, and an activity file with a boolean or non-integer version is ignored.
- Omitted rows in the ranking input are bounded to a quarter of the budget, so they no longer push top-ranked candidates out.
- Rank bug step: fold entries are read at most MAX_BATCHES (100) and their drops are logged at most 20 lines plus one summary line, so a large bug step result no longer produces hundreds of log lines.
- Rank summaries at the smallest size keep their id instead of blanking it.
- Shell completion no longer offers the top-level commands after an unknown subcommand such as `orch accept <TAB>`; it offers nothing there, as the command does not exist.
- Sub-tickets created by a plan or replan run no longer keep a `needs-human`, `awaiting-review`, `ready-to-merge` or `awaiting-repo` label copied from their parent; orch removes it after the run and logs each removal.
- The `close-candidates` step no longer closes a candidate that its change covers only in part: a proposal declares `Coverage: <id> full` or `Coverage: <id> partial: <what remains>`, and a partly covered candidate (or one the proposal names in a non-goal or deferral without a declaration) stays open with a note naming the change and the remaining part.
- The final run of a replanned ticket and its review now see the goals of the closed sub-tickets as a "Replanned scope" section, so the review no longer asks to undo narrowing the split chose on purpose.
- The ranking ticket is no longer held by the WIP limit.
- `orch release after <id>` now works with the real `bd`, which stores the flag as a JSON boolean: orch reads it back and a merged ticket flagged that way triggers the release.
- `orch status` and `orch pending` mark each ready-to-merge entry with whether it needs your approval (`orch approve <id>`) or not, so a sub-ticket that merges into its change branch is no longer mistaken for one waiting for you; the status headline counts the ready-to-merge entries and those that need your approval. `orch graph` is unchanged and still shows `ticket:approval` for every ready-to-merge unit.
- `orch status` now lists a planned change whose integration branch does not exist yet (no ticket has started), marked as not started, instead of hiding it from the Changes section.
- spec-context no longer prints the placeholder "(the repo's schema folder)" when a repo sets no schemas_dir: the OpenSpec config and the Spec Kit constitution leave the schema part out, and name the folder when schemas_dir is set.


## [0.50.0] - 2026-11-04

### Added

- New bundled prompt `ranker-bugs.md` for the bug step of the candidate ranking, with the result field `fold` (put a bug into the candidate it belongs to) and the placeholder `$RANK_DETAILS` (a folder with one full detail file per candidate). The bug step is reused without an agent run while its input is unchanged. Rank lines of the run journal gain the fields `step` (`bugs` or `final`) and `prompt_bytes`.
- The docs have a "How orch works" section with a short page per mechanism; `orch doctor` hints and the generated CLI, configuration and prompt references link to it.

### Changed

- In a repo with `integration_branches = true`, a replan of a ticket outside a change into two or more sub-tickets now builds them on one integration branch `<prefix>/replan-<ticket>`; the replanned ticket merges them into the base branch once, with one full merge gate and one approval.
- Running new work now counts against `wip_limit`, so new work starts only while the tickets in review or merge plus the running new work are below the limit; raise `wip_limit` by one to keep the old headroom.
- The candidate ranking now runs as two agent runs in one ranking ticket: a bug step (`ranker-bugs.md`) that handles the bug rows, then a final step (`ranker.md`) that ranks one short summary per open candidate. Each step's prompt is at most 51 200 bytes (before: one prompt of up to 120 000 bytes), so every open candidate, up to 100, gets a row and the bugs are no longer cut away. The final step's bug fields are ignored with one log line: a custom `ranker.md` keeps working, but should drop its Bugs section; a custom template that leaves under 4 096 bytes for the input gets `needs-human`.

### Fixed

- A burst of new starts right after a merge no longer fills the review queue, and a start of a new tool key no longer waits until nothing else runs: it uses an estimate of the same work or type in the repo.
- A candidate ranking no longer asks you to accept a housekeeping close whose candidates are already closed (for example by the change pipeline): the row shows as applied, and accepting it reports "already done".
  A ranking triggered by a change merge also leaves out the candidates that change names, because the change pipeline closes them itself.
- A release's follow-up step no longer re-versions follow-up tickets of changes already contained in an earlier release tag or whose title already carries a version.
- A state merge no longer drops a change's integration branch record, and orch adopts its own integration branch (no commits beyond the base) instead of refusing it as foreign.
- A ticket run that starts no agent now says why in the log.
- The loop no longer stalls silently when a dispatchable ticket does not start: a stale agent hold of a pipeline is dropped, `orch status` and `orch queue --all` show why the ticket is refused ("Not starting: ..."), the log names each change of reason once, and after 10 passes with no job running orch logs a warning and notifies you.
- `orch graph` reads the dependencies of all shown tickets of a repo with one `bd show` call instead of one call per ticket, so it runs much faster on large workspaces.


## [0.49.0] - 2026-11-03

### Added

- A release pipeline per repo (`[repos.<db>.release]`) releases what is on the base branch when `orch release start`, the step `trigger-release` or a merged ticket flagged with `orch release after` requests it; its holds no longer hold the change pipeline.
- `orch spec-context` prints the agent context for OpenSpec (`openspec/config.yaml`, with `--write`) and Spec Kit; `orch skills install` installs bundled skills for onboarding and operating orch; `orch init --detect --json` prints the project inventory.

### Changed

- Internal: one parser for stored timestamps; stored formats unchanged.
- Internal: one terminal sanitiser for agent text; output unchanged.
- Internal: shared step-kind lookup and config-file locator.
- State, progress, pool, result and wrapper files are written with fsync before the atomic replace.
- The `release` step in `[repos.<db>.pipeline] steps` is deprecated: it still works and logs a warning; move it to `[repos.<db>.release]`.
- `orch spec-constitution` is deprecated in favour of `orch spec-context --format speckit` and will be removed in the next release.

### Fixed

- A merge gate that fails at pytest collection (xdist "Different tests were collected", a pytest collection error, a crashed worker, or a JUnit report whose only failures are worker ids or "collection failure") is no longer rerun without `-n`, so it can no longer pass as flaky; the send-back reason names the collection problem.
- A release now checks that the release branch is contained in the change's commit before its gate runs, so a base that moved on after the change merge holds at once with `merge <release_branch> into <base> first`, instead of after a long release gate.
- A ticket flagged `release_after_merge` that is reopened and merged again no longer requests a second release once its first request was taken.
- Crash recovery closes an interrupted ticket whose branch was already merged into its target instead of starting a new agent run on it.
- Every ticket orch creates (hold, human, follow-up, review, conflict-resolution, question, backlog and debt tickets) now carries an `orch-key:` marker and is looked up before it is created, so a crash between creating the ticket and saving state no longer leaves a duplicate.
- Tab after `orch candidates accept` now offers the row numbers of the current ranking and `all`, each with its row's action; numbers already typed are left out.
- The spec-context doctor check no longer passes a base branch that starts with `-` to git as an option; it skips such a repo.
- `orch skills` now skips unsafe, non-regular or oversized skill overrides with a message, replaces a symlinked `SKILL.md` on `--force` without touching its target, and still lists the bundled skills when `orch.toml` has a syntax error.


## [0.48.0] - 2026-11-03

### Added

- An answer can name tickets the blocked ticket must wait for: the answerer's optional `depends_on` result field adds validated blocking dependencies, so a ticket whose answer says "rerun after X merges" no longer reruns and fails before X is merged.
- The candidate ranking now also sees open bugs and untriaged backlog tickets. It can batch bugs into one integration branch that merges into the base branch once, attach bugs to a change, and turn design-sized bugs into candidates; `orch backlog` records `--file` and `--affects`.

### Changed

- Pipeline configuration now requires `command:install` to be followed immediately by `restart-self`.

### Fixed

- A Codex run that prints `ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue.` now pauses the `openai` provider as a quota limit and reopens the ticket without counting an attempt, instead of failing the run; the notification names the provider and the reason.
- A change merge now carries the `Reviewed-by` trailer like a ticket merge, and a ticket merge no longer raises when closing the ticket fails after the branch moved; both merge paths finish through one shared epilogue.
- A concurrent reorder of the pinned candidates by an operator now survives a job that consumes a pin; if both reorder differently, the saver's order wins and a warning names the dropped order.
- A malformed bug-batch record in the state no longer stops the spec sync.
- A pipeline wait that has cleared now advances within one poll interval even while tickets or merges fill every job slot, also with `max_parallel = 1`: ticks of cheap pipeline steps take no slot, ticks of long steps (`command:`, `release`, `follow-up`, plugin steps) still count against `max_parallel`, and a tick skipped for lack of a slot is logged. `orch status` lists running pipeline ticks under Jobs, and `orch pipeline` (and `--json`) shows the time of the last tick.
- A ticket whose work was merged is now closed even when a blocking dependency was added during its run; the open blockers are logged instead of the close failing with a dispatcher error.
- After a crash between creating an OpenSpec archive ticket, change ticket or planning ticket and recording it, orch now adopts the existing ticket instead of creating a duplicate.
- After a hard crash between creating a review ticket and saving its request, the restart now adopts that review instead of resetting the ticket, so the ticket no longer waits for an orphaned review forever.
- An agent run or gate that waits for admission no longer keeps its job slot; another job may start, and the waiting start gets the next free slot before new jobs.
- An expedited unit now goes first in its merge queue instead of waiting behind higher-priority ready-to-merge tickets.
- Every hold for a human (merge blocked by the environment, a held pipeline) now emits the `needs_human` hook event together with its notification, as the plain needs-human hold already did.
- Every merge of a base branch into a branch (dispatch sync, integration branches, the release merge-back, the review preview) now runs with the repository's git hooks and rerere switched off, so no repository hook code runs in orch's own merges.
- Expediting a candidate now expedites the change ticket the pipeline creates from its batch: the new mark sits where the candidate's mark is, and the log says `expedite: <candidate> -> change <epic>`.
- Fix id allocation when an ID immediately follows an ANSI escape sequence.
- Gates and agent runs now get a fixed `COLUMNS=200` and `LINES=50`, so output that wraps at the terminal width (such as argparse help) no longer differs with the width of the pane orch runs in.
- Log and journal merge gate runs discarded because the target branch moved, naming the new target commit.
- Operator changes written while a running job saves its own copy of the state are no longer lost: expedite marks and candidate pins are merged per entry (also when the last mark is removed), a newer manual pause survives a stale quota expiry, and every concurrent change is logged naming the saving job, the entries or fields involved and, as a warning, any change that was lost.
- Orch-created tickets are found again by an `orch-key` marker after a crash, so a restart no longer leaves a duplicate.
- Podman pods that podman-compose creates without a compose project label are now matched by their exact name `pod_<project>`: a sweep after an agent run no longer removes the pod of a running lease, and lease teardown and the clean-up at start no longer leave pods behind.
- Questions for an answer agent now run before new work and are no longer held by the WIP limit; `orch questions` counts them, `orch status` marks them as answer agent, and `[general] question_wait_minutes` (default 60, `0` off) logs a question that has waited too long.
- Release gate now reruns a failing run with `gate_rerun`, classifies environment failures and journals reruns exactly like every other gate (stage `rerun`, `rerun_of` `release`).
- Test-suite fix: the leaked-process guard no longer fails a run whose last child is still exiting.
- The `orch doctor` live probe now starts the agent CLI with the same environment scrub as real agent runs.
- The candidate ranking no longer fails with `Argument list too long` on a large backlog: the cap now applies to the whole rendered ranking prompt (120,000 bytes, below the Linux limit of 131,072 bytes for one argument), and the ranking lists what it left out.
- The ranking ticket is now created at priority 0 so it no longer waits behind P1/P2 work while the propose step waits for it.
- The three writers of `state.json` (state save, id allocation, remote run count) now share one read and one write under the state lock; loading or saving a corrupt or non-object `state.json` fails with the same `cannot read state.json` error everywhere.
- `gate_cpu_target` now limits the gates' own CPU share: only running gates count against it, while `cpu_target` still applies to every start.
- `orch candidates` now shows for every row whether it is applied, applied automatically at the current autonomy level, or needs `orch candidates accept`; the footer counts the rows that need accept and names their numbers, and at autonomy 0 it says that accept is refused. `--json` adds the per-row fields `state`, `needs_accept` and `auto`, and the top-level `needs_accept` list.
- `orch status` lists a ticket that carries both `needs-human` and `human-task` (such as a pipeline hold) once instead of twice; the header counts still count it under each label.
- `orch status` now lists running summary and pipeline jobs under Jobs, and shows waiting starts even when no job runs.
- orch refuses to move any branch it is not allowed to move, and the release branch is now moved through the same guarded path (branch lock, compare-and-swap) as other branches.


## [0.47.0] - 2026-11-02

### Added

- Configuration now has the scopes orch, team, user, machine, workspace, repo and component, in this order. Each key declares the scopes allowed to set it. New: the optional `user.toml`, a pinned team file (`[team]`), a reviewed repo file (`[repos.X] repo_config`), `[layer] unset`/`lock`, and `orch config show`, which prints each effective value with the file and line that set it.
- Tools can declare a `tier` (`small`, `standard`, `frontier`) and `capabilities`. Roles can request a `tier` and `needs` instead of listing tools, and orch picks a matching tool that is installed and not paused. Reviews of such roles run at the implementer's tier or higher, on another family first with `cross_family`.
- orch can push a waiting unit's branch and open a pull request (GitHub) or merge request (GitLab) with the review summary, configured per repo in `[repos.<db>.review_requests]`; an approval there by a listed approver at the same commit counts like `orch approve`, and `orch doctor` checks the access (ADR-0090).
- orch can reach a container engine configured in the new `[containers]` table (rootless Podman, remote engines, rootful only with `allow_rootful`), checks it in `orch doctor`, removes its own leftover containers at start, and removes engine objects an agent run leaves behind.

### Changed

- Agents no longer receive `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` or `CONTAINER_SSHKEY` from orch's environment.
- Clarify that `orch doctor` loads plugins while its configuration check only recognizes built-in pipeline step kinds.
- `machine.toml` may now set the keys the catalog allows at machine scope, such as tool commands and `gate_shell`; other unknown tables stay ignored and `orch doctor` warns about them and about `[schedule]`, `[profiles]` or `[host]` in `orch.toml`.

### Fixed

- A file name containing a carriage return is now reported as is in merge conflict messages, instead of with the `
  ` turned into a line break.
- A planning ticket that a security measure creates under a change epic now keeps the `test_commands` of the tickets it files next to itself; they were ignored as not created by the run.
- A release run's own `command:install` step no longer stops agent runs in flight as needs-human: a run that overlapped it is reopened and retried after the restart, without counting an attempt. An installation change at any other time still stops the loop.
- Archive validation failures now retain the error details needed to identify the failing item.
- Fixed: a question ticket asked by a merge-resolve ticket no longer waits behind its held change, so the resolution is no longer deadlocked.
- Merges no longer run inside review, implementation, archive or spec jobs: those jobs only mark the unit ready to merge, and the merge queue job of the target merges it, so two merges into one branch never gate at the same time and a passed merge gate is not made worthless by a concurrent merge; a change merge also holds its integration branch.
- Team and repo configuration files that are not valid UTF-8 are now rejected (the repo file ignored with a log line) instead of being applied with replacement characters.
- The bundled architect, system-architect, security-architect, system-security-architect, worker, tester and proposer prompts now state the shape and limits of the optional result field `decision` (one line of at most 600 characters, `adr` null or `ADR-NNNN`, at most 5 `areas` and `supersedes`), so agents no longer fail an attempt on it.
- The output of `orch config show --json` is one JSON document again when a repo config file is ignored; the log line goes to stderr.
- The start clean-up of container engine objects now logs a listing that is not JSON instead of silently treating it as empty.
- The test suite now resets the global config before and after every test, so a test that reads it must load one and no longer passes or fails by the order of the tests in a worker.
- `orch logs` ticket completion now shows ticket titles in zsh and fish.
- `orch run` no longer dies when its console reader goes away (for example `tee` killed by Ctrl-C in `orch run 2>&1 | tee log`): the first interrupt still stops gracefully and saves its state. orch now also keeps its console output in `<data_dir>/console.log`, so no `tee` is needed.

### Security

- A `[layer] unset` entry for a key the layer's scope may not set is now a scope violation, so a repo file cannot drop a workspace-only setting such as `gate_backends`, `base` or `approval`.
- Pipeline command steps now wait for running agent runs and no agent starts until orch restarted, so an agent's reinstall of orch during a release install always stops the loop for a human.


## [0.46.0] - 2026-10-31

### Added

- A security review can mark a new threat as `pre_existing`; orch then files its threat-model ticket on the base branch.
- A ticket's gate command can live in its Beads metadata key `test`; orch writes it for the tickets it and its planners create, and quoted `TEST:` lines in such a ticket's description no longer run.
- Gates can run through pluggable backends per stage (`[repos.<db>.gate_backends]`, default `shell`), replayed with `orch gate run`, with a `gate-definition` approval rule and a `gate-backends` doctor check.
- Shell completion now offers tickets, questions, repositories and other names for every argument; zsh and fish show ticket titles, and the wheel ships zsh and fish loaders.
- `orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>` takes registered decision records out of the prompt: retired, or superseded by a later record, with the reason kept in the state and as a Beads comment; `orch decisions list` shows them as `retired` or `superseded by <id>`.
- `orch flow show` prints the change and ticket flow as text, Mermaid, DOT, BPMN or the `orch-flow` JSON document.
- `orch graph` shows how tickets, changes, reviews, questions and work packages relate across repos, where each stands in the flow, its queue position, loop counts and measured path, as text, Mermaid, DOT, BPMN or the `orch-flow` JSON document.
- `orch init` detects Rust, Maven and Gradle projects. The docs and templates show gates and JUnit reports for Go, TypeScript, Rust and Java, and `orch doctor` warns when a test budget gets no JUnit report.
- orch writes each ticket's attempt counters, branch, findings and history to the ticket's Beads metadata (`orch`) and claims the tickets it runs with its own instance id, so another node and other tools can read them.

### Changed

- A threat-model ticket from the security review of a change's ticket is filed below the change's epic and merged into its integration branch, so it reaches the base branch with the change merge instead of conflicting with the running change.
- Planners hand each ticket's test selection in the result field `test_commands` instead of a description line; a ticket with the `test` field ignores `TEST:` lines in its description.
- Shell completion now requires the optional `beads-orch[completion]` extra; without it, Tab offers nothing. Only path arguments complete file names, and `orch __complete` is gone.
- `orch init` no longer writes `npm test` for a `package.json` without a test script: it leaves `test_command` empty and says to set it.
- orch no longer dispatches a ticket that another actor has claimed, and the assignee of a ticket orch runs is its instance id (`orch-<12 hex>`) instead of the git user.

### Fixed

- A plan result without a spec in the same repository can no longer write gate commands to its own ticket, to an ancestor ticket or to an unrelated ticket; only tickets the plan created are accepted.
- A remote gate backend's pass is no longer accepted when the worktree moved to another commit while orch waited for the result.
- Concurrent state saves no longer drop tickets from a change's ticket record: tickets added or removed by two orch processes are merged instead of one side replacing the other.
- Sub-tickets created by a replan no longer keep the `role:replan` label that Beads copies from the replanned parent, so they are no longer replanned again in an endless nesting.
- `orch decisions retire` now also removes the Unicode line and paragraph separators (U+2028, U+2029) from the reason before storing it.
- `orch graph` no longer crashes on a malformed or non-object question file; such files are skipped.


## [0.45.0] - 2026-10-30

### Added

- A change pipeline can keep more than one change in flight: `max_changes` lets `plan` plan up to that many changes at once, and `propose_early` proposes the next change while the current ones are still worked (needs `integration_branches = true` and autonomy 3).

### Changed

- The candidate ranker sizes batches by definitions (`S` up to 5 tasks, `M` 6 to 9, `L` 10 to 15, and the new size `XL` above that, for several subsystems, a new repo or UI, or open product questions). An `XL` batch is flagged with a reason starting `too big:` and a proposed `split`; orch accepts `XL` as a batch size.
- The change pipeline no longer proposes a batch while a ticket named in its `blocked_by` is open.

### Fixed

- Early runs started at propose now propose the next ranked change instead of repeating the finished run's change.
- Show a description of what each `orch` command and nested action does in its `--help` output.
- The released notification now names every change the release ships, not only the pipeline run's own change, and shows a count when the list is cut.


## [0.44.0] - 2026-10-30

### Added

- Bash tab completion for `orch` now works right after installing with pip or pipx where bash-completion is loaded: the wheel ships a loader at `share/bash-completion/completions/orch`. `source <(orch completion bash)` still works for other shells and setups.
- Decisions are Beads records of type `decision`: architects report them in the result field `decision`, orch records them when the ticket merges, and the prompt shows the ones that apply; `orch decisions import`, `list` and `accept` manage them.
- The machine-settings profile key `gate_cpu_target` admits gates against a lower CPU share than agent runs (default: `cpu_target`), so cheap agent runs no longer wait behind gate load.

### Changed

- The pipeline step `follow-up` no longer needs a release: a change merged without a release gets its Workflow follow-up as an `(unreleased)` ticket, and the next release adds its version.
- The security architect prompt names the model files dfd.md, threat-model.md, security-requirements.md and risk-register.md; an existing one-file model keeps its layout.
- `decisions_file` is deprecated: it is still read for one release; import it with `orch decisions import` and remove the key.

### Fixed

- A decision registry entry whose change name is a path such as `../x` is now dropped at load, and a directory named like an ADR file no longer aborts the decision import.
- An archive ticket that is sent back after a failed merge now archives the change again from the current base branch and retries the merge, instead of stopping as needs-human.
- The worker and tester prompts now name the repo's `gate_setup` (new placeholder `$GATE_SETUP`), so agents run their `TEST:` line the way the gate does instead of asking why pytest is missing.


## [0.43.0] - 2026-10-29

### Added

- Notifications are typed events with per-event settings in [notify.events], per-window settings in machine.toml profiles and several channels at once; orch now also reports runs, releases, change merges and rankings as low-priority info events, which [notify.events.info] enabled = false turns off.


## [0.42.0] - 2026-10-29

### Added

- `orch doctor` warns about features of the installed orch that `orch.toml` does not set up (check `config-coverage`): candidate ranking, the change pipeline, the `follow-up` step, gate scopes and notifications; plugins can register their own features with `hooks.register_feature`.


## [0.41.1] - 2026-10-29

### Fixed

- `orch run` no longer hangs when Ctrl+C arrives while the loop is between two waits.


## [0.41.0] - 2026-10-29

### Added

- Added an architecture overview page to the docs; it is the first entry in the Architecture section of the documentation navigation.
- Journal lines record the host, and gate lines the usable CPUs, CPU model and memory; like-gate comparisons no longer mix machines, `orch metrics --host` filters by host, and `machine.toml` can name the host with `[host] name`.

### Fixed

- The documentation site now draws the Mermaid diagrams of the architecture and threat-model pages instead of showing their source text.


## [0.40.0] - 2026-10-29

### Added

- `orch prompts show` prints the prompt a role or a ticket's next run gets, each part with its source, and `orch doctor` warns about a `prompts_dir` copy that differs from the bundled prompt.

### Fixed

- `orch prompts show --ticket` now refuses a ticket id that starts with `.` or `/` or contains `..` with `invalid ticket id`, before any `bd` call.


## [0.39.0] - 2026-10-29

### Added

- A new pipeline step `follow-up` turns the Workflow follow-up of a released OpenSpec change into one standalone human task, and a plan that files it as a ticket of the change is sent back.


## [0.38.0] - 2026-10-29

### Added

- Gate rules in `orch.toml` choose the gate command by the paths a merge or attempt changes; any uncovered path keeps the full gate, and the release always runs `test_command`.

### Fixed

- A concurrent state save no longer restores a cleared `open_plan` on a spec record, and a record whose `open_plan` ticket is already closed is repaired, so a change no longer waits forever for its archive ticket.


## [0.37.0] - 2026-10-29

### Added

- A documentation site built with Sphinx from the existing Markdown for GitHub Pages and ReadTheDocs, with a label reference checked against the code and generated CLI, configuration and prompt references; install the tools with the `docs` extra.

### Fixed

- A replan now keeps the replanned ticket's commits under `refs/orch/replanned/<ticket>/<n>` and tells the replanner and the sub-tickets, instead of dropping them with the branch.
- An agent now gets the ticket's own notes (for example a decision set with `bd update --notes`) in its prompt under `## Ticket notes`, right after the description; notes of the parent, epic or change ticket and comments stay out.
- The docs workflow deploys to GitHub Pages only when the `DOCS_PAGES` repository variable is `true`.


## [0.36.0] - 2026-10-28

### Added

- orch logs the start of pipeline steps and release sub-steps, a heartbeat every 5 minutes with an estimate, shows the current activity in orch status, and adds orch queue.


## [0.35.3] - 2026-10-28

### Fixed

- A pin now ends when its candidate is closed, stops being a candidate or its change is proposed; `orch candidates` no longer reports closed pinned candidates as missing.


## [0.35.2] - 2026-10-28

### Fixed

- `orch ids` and `orch-agent ids` no longer fail with `no REQ- ids of 6 digits left` or jump because of example ids such as `REQ-999999` in the docs; ids more than 100 above the rest are ignored.


## [0.35.1] - 2026-10-28

### Fixed

- With max_parallel above 1, the release step and the start of a change's ticket no longer move a branch under a running merge, so those merges no longer repeat their merge gate.


## [0.35.0] - 2026-10-27

### Added

- `orch ids` and `orch-agent ids` reserve ADR, requirement, risk and other sequential ids across every local branch, and the bundled prompts use them, so parallel changes no longer pick the same number.


## [0.34.2] - 2026-10-27

### Fixed

- A ticket merged into the base during a release no longer holds the pipeline at the merge back unless it conflicts.
  A change without changelog fragments passes `release`, `command:` steps that use `{version}` or `{tag}` and `restart-self` without a hold.
  `orch pipeline skip release` keeps a tag the release already created.


## [0.34.1] - 2026-10-27

### Fixed

- A journal gate line with an absurd `gate_workers` value now reads as an unknown profile instead of being shown as a profile.
- The test budget's wall delta and noise, the gate-debt median, the `orch metrics` gate medians and the gate admission estimates compare only gates with the same worker count and niceness; gate lines record `gate_workers` and `nice`; older lines count as `workers auto, nice 0`.


## [0.34.0] - 2026-10-27

### Added

- Needs-human triage: a work role with `question_triage` can set `needs_human_triage = true`, so a ticket that reaches `max_attempts` or `max_review_rounds` goes to the triage answer role first, once per ticket and cause; its answer resets that limit, an escalation sets `needs-human` with the reason.


## [0.33.0] - 2026-10-27

### Added

- Under `require_approval = "policy"`, a change to a `[plugins] files` entry or a file below `prompts_dir` inside the repo always waits for a human (rule `loaded-file:<path>`), whatever `paths` says; `orch approve`, `orch pending` and `orch status` show the approved tip as its first 12 hex characters, and `orch pending` shows the current tip (`tip <tip12>` or `tip unreadable`) below every `ready-to-merge` row.

### Changed

- A pipeline `human:` task or hold ticket closed during an agent run, before `orch run` started or at an unreadable time no longer advances or resumes the pipeline: it waits for `orch pipeline resume <repo>`, and orch logs, notifies and shows `pipeline <repo>: <id> was closed while an agent run was running; run orch pipeline resume <repo> to accept it`. `orch approve` now prints `<id>: approved at <tip12>; orch run merges it at its next pass.` or `<id>: already approved by <by> at <at> (tip <tip12>); orch run merges it at its next pass.`, and the approval line of `orch status` and `orch pending` is `approved by <by> at <at> (tip <tip12>), merges at the next pass of orch run`; scripts that match the old lines must be updated.


## [0.32.0] - 2026-10-27

### Added

- `orch run` can run several tickets, merges and pipeline steps at once; `max_parallel`, `max_gates`, `memory_reserve_mb` and `cpu_target` in a `machine.toml` profile and `[tools.<name>] max_parallel` limit them; the journal records peak memory and CPU time; `orch status` shows running jobs and waiting starts.

### Fixed

- After the first interrupt, a job still waiting for admission is no longer started when a slot frees; its ticket is reopened.


## [0.31.0] - 2026-10-26

### Added

- An optional machine-local `machine.toml` schedules office and off hours; its profiles hold tickets, merges or pipeline steps, limit gate workers through `ORCH_GATE_WORKERS` and lower the priority of agents and gates; `orch status` and `orch doctor` show the active window.


## [0.30.0] - 2026-10-26

### Changed

- Security agents follow a fixed threat-model scope, rate risks 1–4, accept only low risks themselves and ask the human for every other acceptance. Security reviews report new threats only above the acceptance band, with the rating in the text, and report concurrency and correctness bugs as findings.


## [0.29.0] - 2026-10-26

### Added

- Each change gets one change ticket `Change <batch>` (or `Change <folder>` for `orch plan --change`/`--spec`) with its proposal, plan, planned tickets and archive ticket below it, and its candidates linked.

### Changed

- Gate-debt tickets now do work instead of closing as no-ops: the ticket description opens with a `## Gate debt` heading, and the bundled tester prompt has a gate-debt mode for it (merge, demote or remove tests while keeping every requirement id and spec scenario covered, run only the changed test files and the unit tier, report the estimated saving per file). The description no longer asks the agent to run the full merge gate twice and report wall times; orch measures after the merge, and the reviewer judges coverage and per-file durations instead. When the previous gate-debt ticket closed without a change, the next one names it.
- The planner now creates every ticket below the change ticket, plans with tickets outside it are sent back, and reviews and defect fixes are created below their ticket.

### Fixed

- A leftover conflict marker in a file whose name contains a colon (for example `a:b.py`) or a newline is now reported under its full name instead of being cut at the first colon.
- A ticket whose run changes nothing (a handler that returns "retry" without a state change) is no longer picked again forever within one pass, which blocked every other repo at full CPU. orch logs it once and skips it for the rest of the pass; the next pass picks it again.
- An `orch ask` that is cut off after it created the question ticket no longer leaves a question nobody can answer: the question is recorded right after the ticket is created, and the next pass or a replay of the ask completes it (block link, system mirror ticket, human notification). The `needs-human` text and the `orch answer` error now say how to resolve an older ticket without a question file.
- Conflicting file names with non-ASCII characters (for example `ä.py`) now appear as written in conflict findings, resolution tickets and needs-human text instead of as git's octal-escaped form.
- Gates and agents no longer fill the system temp dir: every gate run and every agent run gets its own temp dir as `TMPDIR`, `TEMP` and `TMP`, below the new optional key `[workspace] temp_root` (default `<root>/.orch-tmp`, outside every worktree), and orch's own gate files live there too. The directory is removed after the run, also when the gate is killed at its deadline, so pytest basetemps of killed gates no longer stay for three days; what a killed orch leaves is removed at the next `orch run` start (only orch's own run dirs of finished processes; other entries are kept and logged, and a `temp_root` that would contain the workspace, a repo or the system temp dir is rejected at load), and the new `orch doctor` check `temp` shows the root's entries and size. Gate reuse is unchanged (ADR-0042).
- The log line of a reused question answer no longer repeats the earlier answer, so the asking agent sees it once, on one line. A reused question keeps counting toward the third-question replan; this is now documented and tested.
- `orch questions` and the question notifications now clean agent-supplied question, context, suggestion and option text before printing it, as `orch questions --triaged` already did: control characters are masked and continuation lines are indented, so the full text stays and cannot forge a question header or an answer line.


## [0.28.0] - 2026-10-25

### Added

- A base conflict on a change's integration branch can now be resolved by an agent instead of stopping the change for a hand merge. Set `[repos.<db>] integration_conflict_role` to a work role with a `review_role`: orch creates one ticket for the conflict, a review checks the resolution against git's automatic merge, and the change continues after the normal ticket merge. `orch status` shows `resolving in <ticket>` on the held change. Without the key nothing changes. See `docs/extending.md`.
- Question triage: set `question_triage = "answer-opus"` on a work role and its questions to the human go to that answer role first. It answers questions about the environment and the test scope itself, and escalates the rest to you with a reason. A literal repeat of an answered question on the same ticket gets the earlier answer without a new run. `orch questions --triaged` and an `Answered without you:` section in `orch status` list every answer given without you. The option is off by default.
- The optional key `[repos.<db>] attempt_check_command` runs a repo's static checks before every attempt gate command, including a ticket's `TEST:` line, and names them when they fail.

### Changed

- Work and review prompts send environment and test-scope questions to the agent answerer instead of the human.


## [0.27.1] - 2026-10-25

### Fixed

- `orch metrics` and the ranking step read each repo's tickets once instead of one `bd show` per ticket, so they no longer stall for minutes on a busy machine. The output is unchanged.


## [0.27.0] - 2026-10-25

### Changed

- Review prompts ask for a complete review of the current diff with all findings at once, ordered by severity, rather than judging the commit history. The reviewer's prompt is the same in every round. Later commits on a ticket branch are named `Continue work on <id>` or by their reason, including after a review requests changes.


## [0.26.0] - 2026-10-24

### Added

- Secret references are available for `[notify] ntfy_url` and `ntfy_token`; values in the form `{ secret = "<name>" }` resolve from `ORCH_SECRET_<NAME>` or the system keyring with the optional `beads-orch[keyring]` extra. Use `orch secret set|check|list|rm` to manage secrets, and `orch doctor` now checks `secrets`; secret variables are removed from every child process.


## [0.25.0] - 2026-10-23

### Changed

- `test_budget_s` is compared with the estimated gate time `est_s` of a change's added tests; `orch metrics --tests` and `metrics-budget.csv` gain `noise_s` and `est_s`; orch measures test-debt changes and never notes on a candidate the change closes.

### Fixed

- The change pipeline now waits safely when checking a proposed batch fails, instead of interrupting the dispatcher loop or selecting a batch it could not verify.


## [0.24.0] - 2026-10-23

### Added

- Work tickets whose passed attempt leaves a branch equal to its target now close without review or merge, and change members can wait behind a shared fix when a merge gate identifies failures owned by another member. Replan results can use `depends_on` to wait for another open ticket in the same change, and repeated human questions route to a replan when the configured replan budget allows.

### Changed

- The bundled prompts now tell agents that when an answered question on the same point has not resolved it, they should name the blocking ticket line or spec constraint and offer an option that relaxes or drops that constraint.

### Fixed

- Reading the failing test ids of a gate finding no longer takes quadratic time on a very long first line.


## [0.23.0] - 2026-10-23

### Added

- `orch doctor` now warns about pipeline steps that do not resolve to a built-in step kind; plugin step names are checked when `orch run` loads plugins.

### Fixed

- A bare `python -m pytest` in a checkout or worktree of beads-orch now imports that checkout's `src` (pytest `pythonpath`), so a `TEST:` line no longer fails with `ModuleNotFoundError: beads_orch` outside the gate setup.
- Approving a ticket whose branch has no commit of its own no longer voids the approval when the base update fast-forwards it.
- Reduced transcript-reader memory use with small read limits while preserving bounded reads and skipping oversized lines.


## [0.22.0] - 2026-10-22

### Changed

- Changed: The bundled implementer, tester, reviewer, security-review, proposer and planner prompts now keep agents to their ticket's tests, make them ask instead of installing a missing tool or package, and ask proposals to measure a claimed saving and plan tickets to name their fallback.


## [0.21.1] - 2026-10-22

### Fixed

- Answered questions in agent prompts are listed in answer order with their ids and answer times.


## [0.21.0] - 2026-10-21

### Added

- `orch pause <provider>` and `orch pause --all` pause one provider or every new ticket and agent run until a given end or `orch unpause`; `orch status` and `orch pending` show approvals and pauses.

### Changed

- Gate-debt and test-debt tickets now include the configured full merge gate command and ask for comparable before-and-after wall times and test counts.
- `orch approve` now records the approval bound to the approved branch tip and exits; `orch run` merges approved tickets and change epics at its next pass, and a commit after the approval voids it.

### Fixed

- The integration merge gate's `--orch-affected` selection now also keeps tests that run `orch` as a subprocess when a changed module is reachable from the CLI, so an integration branch no longer turns red unnoticed.


## [0.20.0] - 2026-10-21

### Added

- orch measures each change's test cost at its change merge (`test_budget` in the change record, the `budget` table of `orch metrics --tests`) and, with the new `[repos.<db>]` keys `test_budget_s`, `test_budget_e2e` and `test_budget_e2e_group`, files one `test-debt` candidate when a change exceeds its budget; `orch doctor` checks the budget with `test-budget`.

### Changed

- The bundled implementer, planner, tester and reviewer prompts ask for one test per behaviour, acceptance criterion or spec scenario at the lowest tier instead of full branch coverage; the reviewer treats repeated and over-tiered tests as blocking findings.

### Fixed

- `pytest --orch-affected` no longer exits 5 when the affected selection leaves nothing to run (for example the serial pass after a change that touches no serial test); a plain run without tests still exits 5. Workflow: the `integration_test_command` in this repo's `orch.toml` can drop the `r=$?; [ $r -eq 0 ] || [ $r -eq 5 ]` workaround and run the plain serial command.


## [0.19.0] - 2026-10-20

### Added

- Ticket merges into a change's integration branch can run a cheaper `integration_test_command` (`[repos.<db>]`); every gate gets `ORCH_GATE_SCOPE`, and merge and release gates also get the changed paths in a NUL-separated file named by `ORCH_GATE_CHANGED` and a JUnit report directory named by `ORCH_GATE_REPORT`.
- `orch metrics --tests` lists the slowest tests, files and test groups from the gates' JUnit reports and the full-gate trend per change, and the opt-in `gate_target_s` files one `gate-debt` ticket when the median full merge gate exceeds the target.


## [0.18.0] - 2026-10-20

### Added

- A review role with `cross_family = true` prefers a reviewer of another model family than the implementer, orch notes the reviewing tool on the review ticket, and the ticket's merge commit carries a `Reviewed-by:` trailer from that tool's `[tools.<t>] coauthor`, which is now validated (a string without control characters or line breaks).
- The planner and replanner prompts now list the workspace's configured roles through the new placeholder `$ROLES`, built from the new role keys `description` and `plannable`, and `orch doctor` warns about plannable roles without a description (`role-catalog`) and escalations that only retry (`role-escalation`); `[tools.<t>] coauthor` is now validated and must be a string without control characters or line breaks.


## [0.17.0] - 2026-10-20

### Added

- orch runs a configured change pipeline after each finished change (close candidates, release, commands, restart, propose the next batch, plan), controlled with `orch pipeline`.

### Changed

- The ranker proposes merging candidates only for duplicates; related requests stay separate and are batched together.
- orch candidates pin takes candidate ids, so pins survive a regrouping; batch names still work for now with a warning.

### Fixed

- The test suite switches off git auto-maintenance and gc in its fixture repositories, so background git processes no longer disturb snapshots of `.git`.


## [0.16.0] - 2026-10-19

### Added

- `orch candidates` ranks and batches open OpenSpec candidates with a `rank` agent role, shows the ranking with your pins and expedited work on top, and applies batch labels and housekeeping only within the `[candidates] autonomy` level (0, report only, by default).


## [0.15.0] - 2026-10-19

### Added

- `require_approval = "policy"` decides per merge from rules and a risk score, shows the score in `orch status`, `orch pending` and the notification, and an optional `summary` role writes a review summary for merges that need a human. Policy labels orch has seen on a ticket keep counting after they are removed in Beads and show as `label:<name> (seen)` until `orch approve`.

### Changed

- `[repos.<db>] require_approval` now accepts only `true`, `false` or `"policy"`; other values such as `1`, `"yes"` or `0` stop the configuration from loading with a message naming the key — write `true` or `false` instead.

### Fixed

- A review summary no longer moves or creates branches in the repository, and a summary that is not text now fails as "no valid result".
- The throwaway summary clone no longer fails when a leftover symlink sits at its path; the symlink is removed and the summary run goes on.


## [0.14.0] - 2026-10-18

### Added

- `orch doctor` checks whether orch can run on this host and workspace, `orch completion bash` prints a bash completion script, and every command and option now has help.

### Fixed

- A decision recorded from a question about a change's ticket now belongs to that change and merges into its integration branch, instead of conflicting with it on the base branch.
- Orch status no longer re-reads every ticket without labels from bd, which made it take about a minute on a database of a few hundred tickets.


## [0.13.0] - 2026-10-17

### Added

- orch keeps a run journal, `runs.jsonl` in the data directory, with a line for every agent run and gate, logs gate start and duration, and gains `orch logs` (a ticket's runs with the transcript path) and `orch metrics` (time, tokens and cost per change, ticket, role, tool and day); `[general] journal = false` turns the journal off.

### Fixed

- `orch status` no longer lists the ticket orch is running as possibly orphaned.

### Security

- The read-only Claude tool in the `orch init` templates now forbids Bash and Edit explicitly; `--allowedTools` alone only pre-approves tools.


## [0.12.0] - 2026-10-17

### Added

- `orch expedite` and `orch unexpedite` run a ticket tree or an OpenSpec change first, and `orch status` shows new sections for tickets in review, ready to merge and waiting, plus the pipeline and WIP, expedited and running lines.

### Changed

- orch now runs reviews, rework and the work of changes already in flight before new work, and holds new work while more than 2 tickets are in review or merge; set `[general] wip_limit = 0` to switch the hold off.


## [0.11.0] - 2026-10-17

### Changed

- The bundled tester, worker and planner prompts say which test tier (`tests/unit`, `tests/integration`, `tests/e2e`) a new test goes in when a repo keeps its tests in tiers.
- The tests live in `tests/unit`, `tests/integration` and `tests/e2e` with markers set from the directory, and the suite runs in parallel with pytest-xdist (a new dev dependency) plus a serial pass; see `docs/development.md`.
- `orch run` reads `bd ready` once per database and loop pass and uses the labels it returns instead of calling `bd show` for each ticket, so a loop pass makes fewer `bd` calls.

### Fixed

- A running marker found at startup no longer depends on its PID being dead, so a reused PID no longer leaves an interrupted ticket stuck in progress.
- A second interrupt that arrives right after `orch run` has written its running marker now restores the ticket and exits 130 like any other second interrupt.
- After a clean exit (normal end, `--once`, `--max`, Ctrl+C once) `orch run` clears the holder record in `orch.lock` (the file stays), so the next start no longer logs "previous run ... ended without cleanup"; that line now appears only after an unclean end such as `kill -9`.
- Gate-timeout tests no longer fail under load: the steps that must finish before a timeout now get a 10 s budget while the timed-out command sleeps 60 s.
- Pressing Ctrl+C while `orch run` was writing its log no longer crashes it with a "reentrant call" error; the first interrupt now stops it gracefully as documented.


## [0.10.0] - 2026-10-15

### Added

- New per-repo key `integration_branches` (default `false`): when on, each planned change gets its own integration branch `feature/<change>`, its tickets merge into that branch, and the whole change is merged into the base branch once, after a single `orch approve <epic>`. `orch status` shows the open integration branches in a new "Changes:" block.

### Changed

- Merges no longer run `git merge` in the main checkout, so a main checkout on another branch no longer holds merges. A checkout that has the target branch checked out is fast-forwarded only when it is clean; otherwise the merge is held as before.

### Fixed

- Merges no longer run git commands with the main checkout as the working directory (only `git worktree list` does); reference lookups and the compare-and-swap ref update run from the git directory.
- `orch run --once` now ends when every ticket of a change is held because its integration branch name is invalid or taken, or the change is in conflict, instead of re-selecting those tickets forever.


## [0.9.0] - 2026-10-15

### Added

- New optional `[general] max_sendbacks` setting (default 3, an integer ≥ 1). Gate failures and flaky findings now name the failing tests and the command to reproduce them, gate timeouts keep the tail of the output, and the `gate_flaky` hook gets a `tests` keyword.

### Changed

- A ticket that keeps being sent back now stops at `needs-human` after `[general] max_sendbacks` send-backs (default 3). A run that changes nothing after a send-back counts as a failed attempt, and a conflicting merge of the base branch is left in progress for the agent to resolve instead of being aborted.

### Fixed

- A failed gate attempt's history entry keeps the names of the failing tests even when the gate output is long.


## [0.8.1] - 2026-10-14

### Fixed

- Answer runs on a tool without a shell can record their answer by writing the result file to the new `$RESULT_PATH`, and the continuation and repair messages name that path.


## [0.8.0] - 2026-10-14

### Added

- Roles can list several equivalent tools (`tools = [...]`); orch uses the first one whose provider is not paused, so work continues while one provider waits.
- Tools accept the informational keys `family` and `model`, shown in the start log line and in a new `Tools:` block of `orch status`.
- Tools accept the optional keys `agent` and `provider`, and plugins can register agent strategies.
- Usage limits and network failures of a coding agent pause its provider without counting an attempt; `orch status` lists pauses under `Paused providers:` and `orch unpause [<provider>]` ends them.

### Changed

- An agent run that ends without a result file or writes an unreadable one now gets one free continuation or repair run, and only a repeat counts as a failed attempt; one agent call may therefore take up to twice `timeout_s`.
- Existing `claude` tools now use the `claude-code` strategy automatically: each run gets a session id (`--session-id <uuid>`) and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`. Set `agent = "generic"` on the tool to restore the old behaviour. A tool command that already passes `--session-id`, `--resume`, `-r`, `--continue` or `-c` no longer loads.

### Fixed

- A `codex` tool whose program is written in capitals, such as `CODEX.EXE` on Windows, now gets the `codex` strategy instead of `generic`.
- Preflight now reports a tool configured with a path to a missing or non-executable file, so `orch run` exits 2 instead of dispatching the ticket.
- The bundled `[tools.codex]` command is now `codex exec --dangerously-bypass-approvals-and-sandbox {prompt}`, because codex-cli 0.160 removed `--full-auto`. Existing workspaces: replace the command in `orch.toml` with `["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]` and install codex-cli 0.160 or later. Existing codex tools now use the `codex` strategy with provider `openai`; set `agent = "generic"` (and `provider`) to keep the old values. codex runs without its own sandbox; its isolation is the worktree, the scrubbed environment and the container or VM.
- `orch status` now lists each paused provider with its reason and resume time.
- `orch-agent result` now writes the result where orch reads it, from any working directory (beads-orch-u2x).

### Security

- orch refuses a codex tool whose command contains `resume` or `--last`, so a run can never continue another codex session on the machine.


## [0.7.0] - 2026-10-12

### Added

- Built-in single-repo mode: a workspace whose `system_repo` has `level = "repo"` routes planning, questions, security follow-ups and decision tickets to repo roles; the `system-*` and `answer-system` overrides in `orch.toml` are no longer needed (existing ones keep working).

### Changed

- A `system_repo` with `level = "repo"` next to other repos is now rejected when `orch.toml` is loaded (exit 2); set `level = "system"` for it or remove the other repos.


## [0.6.0] - 2026-10-12

### Added

- Added `attempt_test_command`, an optional per-repo gate command that the attempt gate runs when a ticket has no `TEST:` line; the merge gate still runs `test_command`.
- Added `gate_rerun`, an optional per-repo command that reruns a failed gate once; a pass is reported as flaky in the log, in the `gate_flaky` hook event and in one `Flaky tests in the <db> gate` backlog ticket.

### Changed

- A gate that already passed on the same tree and command is now skipped, at an attempt or at merge, and logged every time; set `reuse_gate_results = false` per repo to restore the old behaviour of running every gate.
- The bundled reviewer and security-review prompts show orch's acceptance-gate result (`$GATE_RESULT`) and no longer ask reviewers to run the full gate; owners of custom review prompts may add `$GATE_RESULT` and drop their own full-gate instruction.

### Fixed

- Flaky-gate notes now keep the last 2000 characters of the first run's output instead of 1200.


## [0.5.0] - 2026-10-11

### Added

- Plan tickets are named after the spec folder, and every ticket of a change carries a `change:<folder name>` label.

### Changed

- Delta plans replace a changed task's open ticket with `bd supersede`, which links it to its replacement.
- Plans of spec folders are now checked against the `Spec tasks:` lines of the tickets they create: a task only the result claims, a line on an epic or a line with free text sends the plan back (BREAKING behaviour).

### Fixed

- A change is no longer archived, and its epic no longer closed, while a ticket below its epic is still open.
- A delta plan of a spec folder no longer keeps stored words that are not task ids in the plan record.
- A replanned ticket is no longer dispatched or merged while its sub-tickets are open: it waits for them and is held with `needs-human` instead of being merged.


## [0.4.0] - 2026-10-11

### Added

- An optional per-repo `gate_setup` in `orch.toml` runs before every gate command in the same shell, and its failure holds the ticket for a human instead of counting an attempt.
- `[general] gate_shell` names the program and arguments that run the acceptance gate (default `["bash", "-lc"]`); preflight checks and logs that shell instead of PATH's `bash`.

### Changed

- The bundled planner and replanner prompts treat a ticket's `TEST:` line as a test selection that runs after the repo's `gate_setup` and show `gate_setup` in the repo overview; owners of custom prompts should adopt the same wording.
- The merge gate now runs the repo's `test_command` (after `gate_setup`) instead of the ticket's `TEST:` line, so narrowed `TEST:` lines no longer narrow the last check before merging; the `TEST:` line is used at merge only when `test_command` is empty.

### Fixed

- The fake `bd` used by the test suite (Python and Go) now serialises concurrent invocations with a lock and writes its store atomically, which fixes a flaky `test_archive_ticket_created_once_when_approve_saves_concurrently`.
- The test suite no longer fails when run from inside an orch agent run (inherited `ORCH_*` agent variables are cleared).
- The test suite now always tests the checkout it runs from, even when the gate sets a relative `PYTHONPATH` or the interpreter has an editable install of another checkout.


## [0.3.0] - 2026-10-11

### Changed

- In prompts, `$ORCH` now renders as `orch-agent`, and agents no longer receive `ORCH_CONFIG`.
- The `spec` entry is removed from the set of commands refused inside an agent run: there is no `spec` command, and `spec-constitution` stays available (read-only).

### Fixed

- Agents now write their result with `orch-agent result`, which rejects invalid JSON before writing (the answerer result now carries `"status": "done"`), and orch names an unreadable result file instead of reporting "agent run failed".
- Processes an agent run leaves behind (for example a background dispatcher) are now ended and logged after the run.
- Replaying `orch ask` (or `orch-agent ask`) with the same ticket, question, context, options, suggestion and answerer now reuses the open question instead of filing it again.
- The `openspec-archive` kind now stops with a needs-human finding when the OpenSpec CLI leaves `openspec/changes/archive/.openspec-archive.lock` behind, instead of committing it and blocking later archives.
- When an agent run changes orch's own installation, orch now stops cleanly after that ticket and asks the human instead of crashing later.
- `orch init` now rejects a DEL character (U+007F) in values written to `orch.toml`, instead of producing invalid TOML.
- orch now restores a ticket an agent closed, claimed or relabeled during its run, and lists closed tickets with unmerged work in `orch pending` and `orch status`.

### Security

- Agents now run without orch's Python environment, and dispatcher commands refuse to act on their own run's workspace.
- The README has a new "Security assumptions" section: a ticket's `TEST:` line runs as a shell command (accepted risk), the dispatcher should run in a container or VM with only the workspace mounted, `[workspace] root` should stay relative, and the workspace belongs on a local filesystem.
- The orch-agent wrapper runs Python with -P, so modules in the agent's working directory can no longer replace orch's own code.
- `orch-agent ask` and `orch-agent backlog` accept their free text as a JSON object on stdin, and the bundled prompts use it, so untrusted text no longer passes through cmd.exe on Windows. The answerer's result now carries `"status": "done"`.


## [0.2.0] - 2026-10-10

### Added

- orch run is now single-instance per workspace, survives Ctrl+C gracefully (first finishes the current ticket, second aborts), and recovers tickets left behind by a crashed run.

### Changed

- `orch init` now writes a single-repo `orch.toml` derived from the current repo (name, base branch, and gate are detected automatically); the multi-repo template has moved to `orch init --workspace`; bundled templates and prompts no longer contain project-specific names.
- orch now bounds replans per ticket (default 1, configurable via `[general] max_replans`); when the limit is reached a replan escalation goes to needs-human instead of looping.
- orch now tells environment and tool faults (a gate or tool that cannot start, a missing command, a rejected command line) from agent failures: they go straight to needs-human without counting an attempt, and at merge they keep the ticket ready-to-merge.

### Fixed

- A Ctrl+C or Ctrl+Break while orch runs a `bd` or `git` call no longer kills that call and crashes orch; the interrupt reaches only orch, which stops gracefully.
- An empty or leftover `orch.lock` no longer blocks `orch run`; the instance lock is now an OS file lock that the kernel releases when the dispatcher exits.
- Fix `toml_str` to reject DEL (U+007F), which the TOML spec forbids in basic strings but the earlier `ord(c) < 0x20` guard missed.
- Fix: `orch backlog` is now idempotent -- a repeated call with the same source ticket (--from) and title returns the existing finding's id instead of creating a duplicate, so an agent that times out after reporting a backlog item no longer duplicates it on retry. (No orch.toml / result-field change; changelog-only, no ADR.)
- Fixed a race in `_acquire_lock` where a delayed process could grab a live lock during stale-takeover, delete it, and acquire the lock a second time; the content-match check now gates the takeover and restores mismatched locks before exiting with code 2.
- Spec archiving no longer deadlocks when the planner writes a `Spec tasks:` line on the epic: `record_plan` now skips root tickets, and `sync_specs` excludes the epic from the all-tickets-closed check (old state files with the epic already recorded are handled too).
- The build-script reproducibility test now builds into a temporary directory instead of overwriting `tests/fakes/bin/`, so `git status` stays clean after `pytest` on machines that have Go installed.
- The environment-failure message for a failing acceptance gate now includes the shell output (for example "No such file or directory") in the log, notification and history instead of only the header line.
- `orch init` no longer reports the base branch as detected when the repository has no commits (unborn branch).

### Security

- Security: CI now reproducibly rebuilds the committed fake-`bd` binaries and byte-compares them against the tree on every PR to `develop`/`main`, automatically catching a source-preserving binary swap (REQ-3) that previously relied only on a manual reviewer rebuild.
- Security: The instance-lock (orch.lock) stale takeover now restores a moved-aside live lock fail-closed and exits 2 instead of overwriting a concurrently cold-started lock, preventing two orch processes from running against one workspace.
- Security: orch.lock stale-lock takeover is now single-winner — a racer that observes a live lock where it expected the stale one restores it and exits 2 instead of clobbering the running instance, closing a same-host double-acquisition race (REQ-7, R-7).
- Threat model: documented the tampering/spoofing risk (R-1) of the committed native fake-`bd` binaries under `tests/fakes/bin/**`, which run directly from the repo via PATH injection. The freshness test verifies the source hash only, so it does not prove a committed binary is the genuine output of its source. Added a DFD for the test-fake flow, a STRIDE table, and two requirements: REQ-1 (freshness test must also check the committed binary hashes and the Go version) and REQ-2 (a reviewer must reproducibly rebuild and byte-compare any `tests/fakes/bin/**` change).
- Threat model: modelled the **same-host concurrent-takeover (TOCTOU)** race on the `orch.lock` stale path — two `orch run` started together on one host can both observe the same dead same-host PID in the check-then-remove-then-recreate window and both claim the lock, running two dispatchers against one workspace. The existing R-4 and the lock STRIDE surface covered only the **cross-host live-takeover** case. Added risk **R-7** for the same-host race (distinct from R-4: needs neither a shared data dir nor a cross-host PID collision), split the lock trust surface into its cross-host and same-host cases, and extended **REQ-7** to require that stale-lock takeover be **atomic** (one racer wins via atomic rename + `O_CREAT|O_EXCL` recreate; the loser re-reads and exits 2) with a new offline security test case (e) for the concurrent-takeover and cold-start races.
- Threat model: recorded a **restore-clobber residual** in the beads-orch-8z9 fix of the `orch.lock` stale-takeover (found in review beads-orch-wl1). The fix adopted construction (ii) — a losing racer moves a concurrent winner's **live** lock aside and **restores** it via a blind `os.replace` before exiting 2 — but the restore is not fail-closed: while the live lock is moved aside `orch.lock` is transiently absent, a fresh cold `O_CREAT|O_EXCL` starter can win the empty slot and begin running, and the restore then **silently overwrites** that fresh live lock, leaving two concurrent runners against one workspace (Spoofing/Tampering of the single-instance guarantee). Inherent to any move-aside-then-restore construction, not a slip of this change. Sharpened **REQ-7** to require a **fail-closed restore** (put the moved-aside live lock back only into an empty slot via `O_CREAT|O_EXCL`; exit 2 on conflict, never clobber), or a construction that never transiently empties the lock slot while a live lock exists, with a new deterministically-ordered security test case (g). Updated risk **R-7** to "partially fixed; restore-clobber residual remains" (residual currently medium until the fail-closed-restore fix lands; score 6, treated, not accepted) and the loop-safeguards trust-surface prose. The fix is carried as implementation work.
- Threat model: recorded that **REQ-7's stale-lock takeover atomicity is defective in landed code** (`loop._acquire_lock`, the `os.replace` path). The implementation renames the observed stale lock to a **per-PID** claim name — so two same-host racers never serialise against each other — and uses the post-rename `claimed.pid == observed_pid` check only to decide whether to **log** "taking over", not whether to abort. A losing racer can therefore `os.replace` a concurrent winner's freshly-written **live** lock out of the way and still recreate the lock, so two dispatchers run against one workspace: the single-instance guarantee the STRIDE model assumes the lock provides is defeated (Tampering/Elevation). Sharpened **REQ-7** to require that a racer which did not win re-read and exit 2 rather than recreate — via a **single shared** claim name, or a per-process rename whose post-rename check **gates the takeover decision** and aborts on mismatch — with a new deterministically-ordered security test case (f) for the clobber interleaving (today's timing-dependent `test_concurrent_stale_takeover` does not reliably exercise it). Updated risk **R-7** to "control defective in landed code" (residual currently medium until the fix lands; score 6, treated) and the loop-safeguards trust-surface prose. The fix is carried as implementation work.
- Threat model: sharpened the committed native fake-`bd` binaries (`tests/fakes/bin/**`) as a trusted executable store and corrected the model to current state — the binaries are committed but not yet executed by the suite and no offline automated manifest check exists yet, so PR review is today's only integrity control. Named the **source-preserving swap** (a binary changed without touching the Go source) as the sharp case: the source-hash freshness check is a no-op for it and REQ-1's per-binary check is defeated by a same-commit manifest edit, so integrity rests on manual review of the manifest's per-binary hashes plus REQ-2's reviewer rebuild. Added REQ-3: an optional Go-available CI rebuild-and-byte-compare job as the only way to catch a source-preserving swap automatically. Updated the DFD, STRIDE table and risk R-1 accordingly.
- Threat model: updated R-1 (committed native fake-`bd` binaries) to current state now that `pytest` executes the native binary directly from `tests/fakes/bin/**` via PATH injection (`conftest`, beads-orch-7gh.10) — the arbitrary-code-execution exposure in the test trust boundary is now **live, not latent**. Recorded that the source-hash freshness test (`tests/test_fake_bd.py`) and the documented reviewer rebuild (REQ-2) have landed, while REQ-1's per-binary-hash + Go-version check and the parity test are still on feature branches, so no automated check ties a committed binary to its source at execution time. Added **REQ-4**: a fail-closed execution-time hash check in the test fixture that verifies the selected binary against `SOURCE.sha256` before PATH injection and falls back to the Python fake on mismatch, so the manifest is more than documentation at runtime (explicitly not a defence against a source-preserving same-commit manifest edit). Updated the DFD (merged execution/source-hash edges now solid; new REQ-4 edge), the STRIDE table and the main-threats summary accordingly.


## [0.1.0] - 2026-10-06

### Added

- First standalone release of the dispatcher as the installable package `beads-orch` with the command `orch`: workspace discovery via `orch.toml`, bundled role prompts with per-workspace overrides, and plugins for custom ticket kinds and event hooks.
- Spec folders as planning input: `orch plan --spec` plans a Spec Kit feature folder or an OpenSpec change (`--change <name>` for short). Planners must account for every task. Planning a revised folder again plans only the delta, and finished OpenSpec changes are archived with the OpenSpec CLI through a reviewed branch, with a check that the delta specs reached the living specs. `orch spec-constitution` prints a Spec Kit constitution that points to AGENTS.md and the ADRs.

### Fixed

- orch no longer crashes on Windows with a `UnicodeEncodeError` when its output is redirected: it reads and writes all files, its own output and subprocess output as UTF-8 instead of the locale encoding.
