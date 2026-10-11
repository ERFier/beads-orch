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

1. **`orch plan`** checks that the folder is on the repo's base branch, recognises its format, and creates a planning ticket with a `Spec:` line.
2. **The planner** gets the format's input section (`openspec-input.md` or `spec-kit-input.md`, both overridable). For OpenSpec this includes the living specs of the touched capabilities, so the planner knows the current behaviour.
3. **Each ticket** carries `Spec:` and `Spec tasks:` lines, so you can trace it back to the tasks it covers.
4. **Coverage check.** The plan must account for every task: covered, or skipped with a reason. Otherwise it is sent back with the gap and the tickets already created.
5. **orch records** the task texts, the base commit, and which ticket covers which task.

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

When every ticket of a change is closed, orch creates one ticket for the `spec-archive` role. It runs **without an agent**:

1. In the ticket's worktree, run `openspec archive <name> --yes` (configurable as `openspec_archive` per repo).
2. If the change has delta specs, check that the archive actually changed `openspec/specs/`. A reported OpenSpec bug could archive without merging the deltas; orch refuses that and hands the ticket to you.
3. Check that the CLI did not leave `openspec/changes/archive/.openspec-archive.lock` behind. Committing it would block every later archive, so orch refuses and hands the ticket to you.
4. Run `openspec validate --all` (configurable as `openspec_validate`).
5. Commit as *Archive OpenSpec change \<name\>*, then merge through the normal approval.

The living specs are therefore only updated after review, like code. When the archive ticket is merged, the change's epic is closed. For Spec Kit, the epic closes when all tickets are merged.

## Branches

Both tools work on their own branch. Planners read the base branch, so merge the folder first. In git-flow repos, do the spec work on a `docs/` branch and merge it into `develop` with `--no-ff`. `orch plan` refuses a folder that is not on the base branch yet.

## Agent instructions

**Spec Kit.** `orch spec-constitution --repo <repo>` prints a short constitution that points to `AGENTS.md`, `DEVELOPMENT.md`, `CONTRIBUTING.md` and the ADRs instead of restating them.

**OpenSpec** writes its own agent instructions. Check them once against your `AGENTS.md`, and make sure nothing tells agents to run `/opsx:apply` or `/opsx:archive`.
