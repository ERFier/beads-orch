## ADDED Requirements

### Requirement: The bug step folds bugs into candidates
The bug step input SHALL hold the bug rows and an index of the open candidates (id, db, title cut at 80, priority, detail file). Its result MAY hold `fold` (bug, candidate, reason). orch SHALL accept a fold only for a bug row with a role, an indexed candidate of the same db, each bug once across folds and bug batches, at most 10 per candidate, and SHALL put a candidate's folded bugs into the `bugs` of its batch. (REQ-545)

#### Scenario: Bug folded into a candidate
- **WHEN** the bug step folds `x-7` into the candidate `x-3` and the final step puts `x-3` into batch `doctor`
- **THEN** the stored batch `doctor` has `bugs` `["x-7"]`, and the final step input showed `x-7` only as a folded id of `x-3`

#### Scenario: Fold across repos
- **WHEN** a fold names a bug of database `a` and a candidate of database `b`
- **THEN** the fold is dropped and the drop is logged

#### Scenario: Bug folded and batched
- **WHEN** `x-7` is in a fold and in the bug batch `gate-bugs`
- **THEN** only its first place in result order keeps it, and the second is logged as dropped

#### Scenario: Folded candidate in no batch
- **WHEN** `x-7` is folded into `x-3` and no batch of the final step holds `x-3`
- **THEN** `x-7` is in no stored batch and a log line names both

### Requirement: An unchanged bug-step input reuses the stored result
orch SHALL store the validated bug-step result with the SHA-256 digest of the bug-step input text, which holds no time, in the state entry `candidates.bug_step`. When a later ranking's bug-step input has the same digest, orch SHALL reuse the stored result, start no bug-step agent and log `candidates: bug step unchanged, reused`. (REQ-546)

#### Scenario: Nothing changed
- **WHEN** a second ranking starts with the same bug rows and candidate index as the first
- **THEN** only the final step starts an agent, and the stored ranking has the same bug batches, triage verdicts, overlaps and folds

#### Scenario: One bug changed
- **WHEN** the title of one bug row changed since the last ranking
- **THEN** the bug step starts an agent and its new result replaces the stored one

#### Scenario: Failed bug step not stored
- **WHEN** the bug step returns no valid entry
- **THEN** `candidates.bug_step` keeps its previous value

## MODIFIED Requirements

### Requirement: Bug rows stay within the input budget
orch SHALL keep at most 80 bug rows in priority, id and database order and list the rest in `omitted_bugs` by id, db and a title of at most 80 characters. When the bug-step prompt exceeds `RANK_STEP_MAX`, orch SHALL move bug rows to `omitted_bugs` before it drops a candidate index row. Bug rows SHALL never take room from the final step (REQ-500).

#### Scenario: More bugs than the cap
- **WHEN** 95 bug rows qualify
- **THEN** `bugs` holds the first 80 in priority order and `omitted_bugs` the other 15

#### Scenario: Input too large
- **WHEN** the bug-step input with every bug row exceeds the step budget
- **THEN** bug rows move to `omitted_bugs` until it fits or none is left, and only then is a candidate index row dropped

#### Scenario: Many bugs, final step unchanged
- **WHEN** 80 bug rows qualify
- **THEN** the final step input holds no bug row and every candidate summary it would hold without bugs

### Requirement: The ranking result can batch and triage bugs
The bug step result MAY hold `fold`, `bug_batches` (name, 2 to 10 bugs of one db, reason), `triage` (id, verdict `design-sized`, reason) and `overlaps` (id, with, reason). orch SHALL accept only bug ids of the input, with a role for folds and batches, each at most once across folds and batches, bug batch names unique with `batches`, and SHALL drop the rest with a log line (REQ-501).

#### Scenario: Bug batch stored
- **WHEN** a result has the bug batch `gate-bugs` with `x-7` and `x-9`, both bug rows with a role
- **THEN** orch stores it and `orch candidates` shows it under the key `bugs:gate-bugs`

#### Scenario: Roleless bug in a batch
- **WHEN** a bug batch names `x-8`, a backlog row without a role, and two bugs with a role
- **THEN** `x-8` is dropped from the batch, the drop is logged, and the batch keeps the other two

#### Scenario: Batch across repos
- **WHEN** a bug batch names one bug of database `a` and one of database `b`
- **THEN** the bug batch is dropped and the drop is logged

#### Scenario: Bug named twice
- **WHEN** `x-7` is in the bug batch `gate-bugs` and folded into the candidate `x-3` of the change batch `doctor`
- **THEN** only its first place in result order keeps it, and the second is logged as dropped

#### Scenario: Unknown verdict
- **WHEN** a `triage` entry has verdict `urgent`
- **THEN** the entry is dropped and the drop is logged

#### Scenario: Bug batch name taken by a change batch
- **WHEN** the bug step returns the bug batch `doctor` and the final step returns the change batch `doctor`
- **THEN** the bug batch is dropped and the drop is logged
