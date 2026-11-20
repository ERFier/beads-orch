# Label reference

`hold` labels and `role:` labels steer orch. Change them by hand only as the "Human may" columns
say: orch restores a hold label or `role:` label that an agent changed during its run, and
setting `ready-to-merge` yourself is never a substitute for `orch approve`.

The page lists every label, dependency type and ticket type that orch sets or reads. A test
checks the label and dependency tables against `src/beads_orch`, so a label the code uses and
the page lacks fails the test suite.

## Labels

A label in the form `prefix:<name>` stands for every label that starts with `prefix:`; the
table has one row for it, not one per name.

| Label | Meaning | Set by | Read by | Human may set | Human may remove |
| --- | --- | --- | --- | --- | --- |
| `role:<name>` | Routes the ticket to the role `<name>` of `orch.toml`; a ticket without a role is never dispatched. | orch (kinds, beads), planner, human | orch (beads, loop) | yes, to route a ticket to a role | yes, to take a ticket away from orch; not during an agent run, orch restores it |
| `awaiting-review` | The work is done and a review ticket exists; orch skips the ticket until the review ends. | orch (kinds) | orch (loop, agents, cli) | no, orch sets it when it creates the review | no, orch removes it when the review ends |
| `needs-human` | orch sets it when a ticket needs a human, with the cause in the log and the notification; orch skips the ticket while it is set. | orch (gitops), human | orch (loop, cli) | yes, to stop orch from picking the ticket up | yes, to retry after you fixed the cause; a held merge also needs `orch approve` |
| `ready-to-merge` | The reviewed work waits for the merge; with approval required it waits for `orch approve`. | orch (gitops) | orch (loop, cli, gitops) | no, never a substitute for `orch approve` | no, orch removes it when the merge is done |
| `awaiting-repo` | The work package was handed to a project repo; orch skips the ticket until the repo's epic is done. | orch (kinds) | orch (loop, agents, cli) | no, orch sets it when it delegates | no, orch removes it when the repo's epic is done |
| `human-task` | The ticket is yours: orch notifies you about it. The label alone does not stop dispatch; a ticket with a role still gets an agent, so leave the role label off. | orch (pipeline), planner, human | orch (loop, specs, cli) | yes, to mark a ticket as yours; remove its `role:` label or add `needs-human` to keep agents off it | yes, once an agent may take the ticket |
| `backlog` | A finding that an agent filed with `orch backlog`; it needs a role before orch runs it. The label alone does not stop dispatch: a ticket that has a role and this label is dispatched. | orch (cli, beads) | orch (beads) | yes, to mark a ticket as a finding; to park it, remove its `role:` label or add `needs-human` | yes |
| `architecture-review` | The ticket is an architecture review: orch renders `architecture-review.md` for it, whatever the role's prompt. | orch (archreview) | orch (kinds) | no, orch sets it when it files a review | no, it ends with the ticket |
| `openspec-candidate` | A proposed OpenSpec change that waits for you to pick it; it has no role, so orch never dispatches it. The label alone does not stop dispatch. | orch (candidates), human | orch (candidates) | yes, to offer a ticket as a candidate; remove its `role:` labels first | yes, to drop it from the ranking |
| `security-sensitive` | The ticket touches security-relevant code. In a repo with integration branches it asks for one change security review of the whole change, before its archive and change merge (ADR-0165), and its tickets get the normal review; elsewhere it selects the security review role for each ticket when a review is configured. Under `require_approval = policy` it makes orch ask a human before the merge when it is in `approval.labels` (it is in the defaults). With `require_approval = false` the label adds no human approval. | planner, human, config (`APPROVAL_DEFAULTS`) | orch (approval, kinds) | yes, to select the security review; it asks for merge approval only under the policy above | yes, but under that policy orch keeps counting a label it has seen (`orch approve` overrides it) |
| `question` | The ticket holds a question that an agent asked with `orch ask`. | orch (cli, kinds) | human | no, orch sets it with the ask | no |
| `review` | The ticket is a review of another ticket's branch. | orch (kinds) | human | no, orch sets it when it creates the review | no |
| `answer:human` | The question waits for a human; no role is attached. | orch (cli, kinds) | orch (state) | no, orch sets it when the answerer is a human | no, record the answer with `orch answer`, which closes the question; the closed ticket may keep the label, and orch removes it when it reroutes the question to an answer role |
| `answer:system` | The question was passed to the system repo's answerer; no role is attached, so orch does not dispatch it. | orch (cli) | human | no, orch sets it with the ask | no |
| `change:<name>` | The ticket belongs to the change `<name>`; its epic and branch follow the change. | orch (specs, kinds, pipeline) | orch (agents, kinds, gitops, beads) | no, orch sets it when it plans the change | no |
| `decision` | The ticket is a decision record (type `decision`, priority 4, no role, so orch never dispatches it). | orch (decisions) | orch (decisions) | no, orch sets it when it records a decision | no |
| `area:<name>` | An area of a decision record, one label per area. | orch (decisions) | orch (decisions) | no, orch sets it when it records a decision | no |
| `batch:<name>` | The candidate belongs to the ranked batch `<name>`. | orch (candidates) | orch (candidates) | no, the ranking sets it | no, the next ranking replaces it |
| `spec` | The ticket plans a spec folder. | orch (specs) | human | no, orch sets it when it plans | no |
| `spec:<format>` | The spec format of the folder, `openspec` or `speckit`. | orch (specs) | human | no, orch sets it when it plans | no |
| `spec-delta` | The ticket replans a spec folder that changed since its last plan. | orch (specs) | human | no, orch sets it when it replans | no |
| `branch:<prefix>` | Overrides the branch prefix of the ticket type; `branch:docs` gives a `docs/` branch. | orch (kinds, specs, state), planner, human | orch (gitops) | yes, to choose the branch prefix | yes, to fall back to the prefix of the ticket type |
| `repo:<name>` | The project repo that a system work package goes to. | planner, human | orch (kinds) | yes, to name the target repo of a work package | yes |
| `upstream:<id>` | The epic comes from the work package `<id>` of the system repo. | orch (kinds) | human | no, orch sets it when it delegates | no |
| `flaky` | A convention for a ticket about an unreliable test; orch does not read it. | human | none | yes, as a mark for yourself | yes |
| `defect` | A convention for a ticket about a bug found by a tester; orch does not read it. | human | none | yes, as a mark for yourself | yes |
| `test-debt` | The ticket records test debt of a change; orch reuses an open one instead of filing another. | orch (debt) | orch (debt) | yes, to mark a ticket as test debt | yes, once the debt is paid |
| `gate-debt` | The ticket records gate-duration debt: orch files it when the median duration of the successful full merge gates exceeds `gate_target_s` over `gate_target_window` gates, or, with `gate_trend_pct`, when that median rises by more than the percentage over the window before it while still at most the target; at most one open ticket of this label per repo. | orch (debt) | orch (debt) | yes, to mark a ticket as gate debt | yes, once the gate duration debt is paid (the gate is faster than the target again) |
| `base-gate` | The bug records a failed full gate on the base tip: orch files it when the base gate (after `base_gate_every` standalone merges) fails as a code failure or timeout; none while one is open ([ADR-0175](../adr/0175-gate-selection.md)). | orch (basegate) | orch (basegate) | yes, to mark a bug as a base-gate failure | yes, once the base is green again |
| `flaky-debt` | The ticket records a flaky test: orch files it when a test's flaky gate reruns reach `flaky_debt_threshold`; at most one open ticket per test. | orch (debt) | orch (debt) | yes, to mark a ticket as flaky debt | yes, once the test is fixed |
| `size-debt` | The candidate records size debt: orch files it when the files over their size limits (`size_budget`) at the base tip add up to more than `size_debt_target` lines; at most one open candidate per repo, and a new one only after the excess grew past the value recorded at filing ([ADR-0169](../adr/0169-size-debt.md)). | orch (debt) | orch (debt) | yes, to mark a candidate as size debt | yes, once the oversized files are reduced |
| `boundary-debt` | The candidate records boundary debt: orch files it when the private cross-module names at the base tip (`boundary_budget`) exceed `boundary_debt_target`; at most one open candidate per repo, and a new one only after the count grew past the value recorded at filing ([ADR-0170](../adr/0170-boundary-debt.md)). | orch (debt) | orch (debt) | yes, to mark a candidate as boundary debt | yes, once the private cross-module names are reduced |
| `path-debt` | The candidate records path debt: orch files it when the second code paths of declared operations at the base tip (`path_registry`) exceed `path_debt_target`; at most one open candidate per repo, and a new one only after the count grew past the value recorded at filing ([ADR-0173](../adr/0173-path-debt.md)). | orch (debt) | orch (debt) | yes, to mark a candidate as path debt | yes, once the second paths are removed |
| `structural-debt` | The ticket is a structural-debt candidate that orch filed from the `structural_debt` result of a merged architecture review ([ADR-0164](../adr/0164-architecture-review.md)); it also has `openspec-candidate` and priority 2. orch files it only when the review merges, and a finding whose ticket exists already, open or closed, is not filed again. | orch (archreview) | orch (archreview); `beads-orch-qy169` reads it later to plan change slots | no, orch sets it when it files the candidate | yes, to drop the candidate |

`label:<n>` in an approval decision is a display form of the policy's matched labels and not a
Beads label. `hk:<n>` is a ranking key of the candidates and not a label.

## Assignee

The assignee is not a label, but it holds a ticket the way a hold label does (ADR-0081).

| Value | Set by | Meaning | Human may |
| --- | --- | --- | --- |
| `orch-<12 hex>` | orch (`bd update <id> --claim` when it runs the ticket) | orch's instance id: the ticket is claimed by that orch; orch clears it when the ticket leaves `in_progress` | not set it; clear it with `bd update <id> --assignee ""` only when that orch is gone, otherwise orch resets it |
| any other name | human, other tools | a person's claim: orch does not dispatch the ticket and logs `claimed by <assignee>, skipped` once | set it with `bd update <id> --claim` to keep orch away; clear it with `bd update <id> --assignee ""` to give the ticket back |

## Dependency types

| Type | Meaning | Created by | What orch reads |
| --- | --- | --- | --- |
| `parent-child` | A ticket below a parent. Created through `--parent` of `bd create`, not with a dependency call. | orch (beads, kinds, specs), human | the tree of a ticket: an open sub-ticket holds its parent, and a change's tickets live below its epic |
| `blocks` | The ticket cannot start before the other one is closed; the default type of `dep_add`, also used explicitly. | orch (kinds, gitops), planner, human | `bd ready`, which leaves out a blocked ticket; a question blocks the ticket it was asked for |
| `related` | A link without an order, between a ticket and the plan, epic or change it belongs to. | orch (beads, specs, candidates, pipeline) | nothing, shown for people |
| `discovered-from` | A finding filed with `orch backlog --from <id>` points back to the ticket where it was found. | orch (cli) | nothing, shown for people |
| `supersedes` | A decision record points to the earlier record it replaces. | orch (decisions) | nothing, shown for people; the registry holds the rule |

## Ticket types

| Type | Branch prefix | What orch does differently |
| --- | --- | --- |
| `task` | `[general.branch_prefixes] task`, default `feature` | nothing |
| `bug` | `[general.branch_prefixes] bug`, default `fix` | nothing |
| `feature` | `[general.branch_prefixes] feature`, default `feature` | nothing |
| `epic` | `[general.branch_prefixes] epic`, default `feature` (the literal `feature` when the `epic` key is absent, not the value configured for the `feature` type) | a change's epic is not held by its open sub-tickets and takes no `Spec:` tasks line; a change merges as a unit through its epic |
| `chore` | `[general.branch_prefixes] chore`, default `chore` | nothing |
| `decision` | none | a decision record (ADR-0074): orch creates it at priority 4 without a parent or role, so it is never dispatched and has no work branch |
