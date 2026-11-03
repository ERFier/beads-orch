# Spec folders as planning input: OpenSpec and Spec Kit

Spec tools handle the front end: what to build, why, and how. orch handles everything after that: tickets, implementation, tests, reviews, merges. Both tools are supported, even side by side in one workspace:

| | OpenSpec | Spec Kit |
|---|---|---|
| Folder | `openspec/changes/<name>/` | `specs/NNN-name/` |
| Recognised by | `proposal.md` | `spec.md` |
| Tasks | `1.1`, `1.2`, `2.1` … | `T001`, `T002` … |
| Behaviour after the change | living specs in `openspec/specs/`, updated by archiving | stays in the feature folder |
| Good for | changes to existing code, iterative work | larger new features, greenfield |

## Workflow

**OpenSpec**
```
/opsx:explore            optional: think it through
/opsx:propose <name>     → proposal.md, specs/<capability>/spec.md (deltas), design.md, tasks.md
merge the change folder into the base branch
orch plan --repo <repo> --change <name>
orch run
                         → once every ticket is merged, orch archives the change itself
```
Not used: `/opsx:apply`, `/opsx:sync` and `/opsx:archive`. orch implements, and it archives with the CLI.

**Spec Kit**
```
/speckit.specify → /speckit.clarify → /speckit.plan → (/speckit.tasks)
merge the feature folder into the base branch
orch plan --repo <repo> --spec specs/NNN-name
orch run
```
Not used: `/speckit.implement`.

Without `--repo`, the folder is planned at the system level (cross-repo work): the system planner turns it into work packages that carry the folder reference.

## What orch does with the folder

1. **`orch plan`** checks that the folder is on the repo's base branch, recognises its format, and creates a planning ticket with a `Spec:` line. The ticket is titled `Plan: <folder name>` (`Replan:` for a delta plan), with `: <heading>` appended only when the folder's first heading is not a template heading (`Proposal`, `Change`, `Feature Specification`).
2. **The planner** gets the format's input section (`openspec-input.md` or `spec-kit-input.md`, both overridable). For OpenSpec this includes the living specs of the touched capabilities, so the planner knows the current behaviour.
3. **Each ticket** carries `Spec:` and `Spec tasks:` lines. The `Spec tasks:` line holds only task ids of tasks.md separated by commas (`Spec tasks: 1.1, 1.2`), or `none (<reason>)` for a ticket that covers no task; any other text is invalid. A task a human must do becomes a ticket labelled `human-task`. The epic gets no `Spec tasks:` line, and orch adds the `change:` label itself.
4. **Coverage check.** orch reads the `Spec tasks:` lines of the tickets the planner created and checks them against tasks.md. A task counts as covered only when a ticket with a role or `human-task` label (not the epic) names it, or the planner skips it with a reason in `spec_tasks_skipped`. `spec_tasks_covered` in the result alone no longer counts. If a task is missing, or a line is invalid (on an epic, or with free text), the plan is sent back with the finding, which names the offending ticket and line, and the tickets already created.
5. **orch records** the task texts, the base commit, and which ticket covers which task.

## Finding a change's tickets

orch labels the plan ticket, every ticket a plan or replan of the folder reports as created, a labelled ticket's replan sub-tickets and the archive ticket with `change:<folder name>`. `bd list --label change:<name>` then shows the whole change. Each created epic also gets a `related` link to the plan ticket. A failure to label or link is logged and does not fail the plan.

Caveats:

- Two folders with the same last path component in one repo share a label.
- A folder name with commas, whitespace or control characters gets no label.
- Changes planned before this release are not backfilled; add the label by hand with `bd label add <id> change:<name>` if you want it.
- orch assumes Beads' hierarchical ids (`x.3.1` below `x.3`). Without them, holds on open sub-tickets and the completion wait are simply absent.

## Revising a folder: delta plans

Specs change while you learn. Edit the folder, merge the edit, and run the same `orch plan` again. orch then:

- refuses if nothing changed since the last plan, or if a planning ticket for the folder is still open;
- creates a **Replan** ticket (label `spec-delta`) under the same epic;
- gives the planner the added, changed and removed tasks, the existing tickets with their status, and the git diff of the folder since the last plan.

The planner plans only the delta:
- **Superseded:** open tickets for changed or removed tasks are closed with a reason.
- **New:** added and changed tasks get new tickets.
- **Follow-up:** merged work that no longer matches gets a follow-up ticket.

The coverage check then applies to the delta: added and changed tasks must be covered or skipped, removed ones withdrawn.

Ticking a checkbox is not a change; task texts are compared without their checkbox state.

## Archiving OpenSpec changes

When every recorded ticket of a change is closed and no other ticket below the change's epic is open (for example one added later, or a replan's sub-ticket), orch creates one ticket for the `spec-archive` role. It runs **without an agent**:

1. In the ticket's worktree, run `openspec archive <name> --yes` (configurable as `openspec_archive` per repo).
2. If the change has delta specs, check that the archive actually changed `openspec/specs/`. A reported OpenSpec bug could archive without merging the deltas; orch refuses that and hands the ticket to you.
3. Check that the CLI did not leave `openspec/changes/archive/.openspec-archive.lock` behind. Committing it would block every later archive, so orch refuses and hands the ticket to you.
4. Run `openspec validate --all` (configurable as `openspec_validate`).
5. Commit as *Archive OpenSpec change \<name\>*, then merge through the normal approval.

If the merge gate fails and orch sends the archive ticket back, the retry does not reuse the old branch. Orch removes the ticket's worktree and branch and archives again, deterministically, from the current tip of the ticket's target: the change's integration branch when `integration_branches` is on, else the configured base branch. A fix made there in the meantime is therefore picked up, and the ticket does not stop as needs-human because the change folder is already archived. If the cleanup fails, orch keeps the retry marker and tries again on the next pass.

The living specs are therefore only updated after review, like code. The change's epic is closed after the archive ticket is merged and nothing else below the epic is open. For Spec Kit, the epic closes when all tickets are merged and nothing below it is open. While orch waits, it logs which tickets it waits for. Folders without an epic, and Beads configurations without hierarchical ids (where no id matches the epic's prefix), keep the old rule: only the recorded tickets count.

After the release, the optional `follow-up` pipeline step reads `## Workflow follow-up` from the archived `tasks.md` at the change merge commit and creates one standalone human task related to the change ticket. The step does not wait for that task to close.

## Branches

Both tools work on their own branch. Planners read the base branch, so merge the folder first. In git-flow repos, do the spec work on a `docs/` branch and merge it into `develop` with `--no-ff`. `orch plan` refuses a folder that is not on the base branch yet.

## Agent instructions

`orch spec-context --repo <repo> --format speckit|openspec` prints the agent context of a repo; without `--repo` it uses the system repo.

**Spec Kit.** `--format speckit` prints a short constitution that points to `AGENTS.md`, `DEVELOPMENT.md`, `CONTRIBUTING.md` and the ADRs instead of restating them. Write it with `/speckit.constitution`; `--write` is refused for this format.

**OpenSpec.** `--format openspec` prints the text of `openspec/config.yaml`: a context and per-artifact rules that tell agents how this workspace works and that nothing may run `/opsx:apply` or `/opsx:archive`. `--write` merges it into `openspec/config.yaml` of the repo, keeping other keys, and commits nothing. An existing context and rules are kept; `--force` replaces them. Review and commit the file yourself. A repo can override the text with its own `openspec-config.yaml` in `prompts_dir` (see [Extending](extending.md#2-custom-prompts)).

`orch doctor` warns (check `spec-context`) when a repo with an `openspec` folder has no `openspec/config.yaml` with a context on its base branch, and prints the `--write` command that fixes it.

`orch spec-constitution` is deprecated in favour of `orch spec-context --format speckit`; it still works, prints a notice on stderr and will be removed in the next release.

The `## Workflow follow-up` section is guidance for a human after the change is released; it does not get its own ticket during planning. A plan that files the workflow follow-up as a ticket of the change is sent back.
