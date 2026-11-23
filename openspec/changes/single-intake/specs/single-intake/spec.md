## ADDED Requirements

### Requirement: A repo with a proposing pipeline has single intake
REQ-763: A repo SHALL have single intake when its `[repos.<db>.pipeline] steps` lists `propose` and `plan` and `[candidates] autonomy` is 3. One function SHALL answer this from the loaded configuration, and a reload SHALL apply a change at the next pass. orch SHALL register the feature `single-intake` with the guide page `docs/guide/how/single-intake.md`.

#### Scenario: Proposing pipeline
- **WHEN** repo `app` has `steps = ["close-candidates", "propose", "plan"]` and `[candidates] autonomy = 3`
- **THEN** `app` has single intake

#### Scenario: Autonomy below 3
- **WHEN** repo `app` has the same steps and `autonomy = 2`
- **THEN** `app` has no single intake, and its bugs with a role start directly as before

#### Scenario: No pipeline
- **WHEN** repo `lib` has no `[repos.lib.pipeline]` table and `autonomy = 3` holds for `app`
- **THEN** `lib` has no single intake

#### Scenario: Reload
- **WHEN** `orch run` runs and `orch.toml` is changed from `autonomy = 2` to `autonomy = 3`
- **THEN** from the next pass on the repo has single intake

### Requirement: No top-level work ticket starts in a single-intake repo
REQ-764: In a single-intake repo the dispatcher SHALL NOT start a ticket whose role has kind `work`, that has no parent, is in no plan record, carries no `question` label, is no conflict-resolution ticket of orch and was not started before. Review, answer and rank tickets, children of an epic and members of a plan record SHALL start as before. Other repos SHALL keep the direct path.

#### Scenario: Bug with a role filed by hand
- **WHEN** repo `app` has single intake and bug `app-9` with `role:worker`, no parent and no plan record is ready
- **THEN** the dispatcher does not start `app-9`

#### Scenario: Bug filed inside a running change
- **WHEN** repo `app` has single intake and bug `app-5.4` is a child of the change ticket `app-5` and has `role:worker`
- **THEN** the dispatcher starts `app-5.4` as before

#### Scenario: Ticket started before the switch
- **WHEN** bug `app-9` has a `runs` entry or a branch from before the repo got single intake, and a review sent it back
- **THEN** the dispatcher starts `app-9`

#### Scenario: Questions and the ranking still run
- **WHEN** repo `app` has single intake, and a question ticket for an answer role and the ranking ticket are ready
- **THEN** the dispatcher starts both

#### Scenario: Repo without single intake
- **WHEN** repo `lib` has no single intake and bug `lib-3` with `role:worker` and no parent is ready
- **THEN** the dispatcher starts `lib-3` as before
