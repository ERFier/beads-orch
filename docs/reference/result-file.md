# Result file

An agent hands its answer to orch in one file, `.orch-result.json`, and nothing else. orch reads it as untrusted JSON and uses only the known fields.

- Write it with `orch-agent result`, which checks the JSON and writes to the path orch gave the run. See [orch-agent result](../extending.md#orch-agent-result).
- The fields, who reads them and what a missing or unparsable file means are in the [Agent contract](../architecture.md#agent-contract).
- The environment variable `ORCH_RESULT_FILE` holds the path; see [Agent environment](../extending.md#agent-environment).
- Which bundled prompt asks for which shape: [Prompt reference](prompts.md).

## `decision`

An architect's result may carry one decision (ADR-0074):

```json
{"status": "done", "summary": "…",
 "decision": {"text": "One line.", "adr": "ADR-0074", "areas": ["docs"], "supersedes": ["beads-orch-abc"]}}
```

- `text`: required string. orch removes control characters and trims it; what is left must not be empty, must be one line of at most 600 characters and must not start with `-`.
- `adr`: optional, matches `ADR-[0-9]{4,6}`, for example `ADR-0074`.
- `areas`: optional list of at most 5 distinct names, each matching `[a-z0-9][a-z0-9-]{0,39}`.
- `supersedes`: optional list of at most 5 distinct ids of registered, not yet superseded decisions of the same repo.

A result with a wrong `decision` is rejected as a failed run with the reason (`decision: …`). Without the field nothing changes. orch only validates the field and keeps the text with the ticket's commit. The record is created during the merge, before the ticket merges, and registered and closed after the merge succeeds, so a ticket awaiting review has no record yet; see [Decision records](../extending.md#decision-records-adr-0074).

## `checklist` and `late` (reviews)

A code review may add an optional per-item verdict before its decision, and mark late findings:

```json
{"status": "changes_requested",
 "checklist": [{"item": "REQ-737 Name as data", "verdict": "F1"}, {"item": "src/a.py", "verdict": "ok"}],
 "findings": [{"id": "F1", "file": "src/a.py:3", "issue": "…", "fix": "…", "late": true}]}
```

- `checklist`: optional list of `item` and `verdict` (`ok` or a finding id). Entries of another shape are ignored; a `changes_requested` without it is accepted.
- `late`: optional boolean of a finding; `true` marks a finding that is new in a later round on code unchanged since the previous round.

From round 2 on, the review prompt holds the previous round's findings of the ticket as fenced data. orch journals the number of `findings` and `late_findings` of every review run, and `orch metrics` shows them per tool (table `review findings`).

## `new_threats`

A security review may report threats as strings or objects:

```json
{"status": "done", "summary": "…",
 "new_threats": [{"threat": "…", "system": false, "pre_existing": false}]}
```

- `threat`: threat description text.
- `system`: optional boolean; `true` routes the threat to the system repo with `role:system-security-arch` in a multi-repo workspace.
- `pre_existing`: optional boolean; only JSON `true` marks the threat as pre-existing. Such threats are not routed below an integration change's epic.

A non-system, non-pre-existing threat from a review of a ticket in an integration change whose merge has not started is filed below that change's epic and merged with the change. It holds the change merge until the threat ticket is closed. Other threat tickets are filed at the top level on the base branch.

## `structural_debt`

An architecture review (the ticket label `architecture-review`, ADR-0164) may report structural debt as a list of objects:

```json
{"status": "done", "summary": "…",
 "structural_debt": [{"title": "…", "details": "…", "files": ["src/beads_orch/kinds.py"]}]}
```

- The field is optional; an empty list means no finding.
- At most 5 entries are read. `title`: required, printable text of 1 to 120 characters that does not start with `-`.
- `details`: optional text of at most 2000 characters.
- `files`: optional list of at most 10 repo paths; a path must be printable, must not be absolute and must not contain `..`.

An entry that breaks a limit is dropped and its index is logged; the other entries still count. orch stores the valid entries on the review ticket. Candidates are filed only when the review merges: each valid entry becomes a ticket labelled `structural-debt` (see [Label reference](labels.md)), and a finding whose ticket exists already is not filed again. A review that is closed without a merge files nothing. See [ADR-0164](../adr/0164-architecture-review.md), Decision 7.

## `test_commands`

A `plan` or `replan` result may carry the gate commands of the tickets it created (ADR-0082):

```json
{"status": "done", "summary": "…",
 "test_commands": {"x-12": "python -m pytest -q tests/unit/test_x.py"}}
```

- The field is optional: an object from a created ticket id to its command. A non-object is ignored.
- Each entry is checked: the key must be a ticket the run created and orch accepted, and the value a string of 1 to 2000 characters with no line break or other control character. A bad entry is skipped and logged without its value; the plan still counts.
- orch writes a good entry to the ticket's metadata key `test` ([Gate command field](../beads.md#gate-command-field)).

## `fold` (rank bug step)

The bug step of a candidate ranking (`ranker-bugs.md`, ADR-0109) puts bugs into the candidates they belong to:

```json
{"status": "done",
 "fold": [{"bug": "x-30", "candidate": "x-3", "reason": "…"}],
 "bug_batches": [], "triage": [], "overlaps": []}
```

- `bug`: a bug row of the step's input with a non-null `role`. A bug is used at most once across `fold` and `bug_batches`, in result order, `fold` first.
- `candidate`: a candidate of the input's index, in the same repo as the bug; at most 10 bugs per candidate.
- `reason`: text, cleaned and cut at 500 characters.

A bad entry is dropped and logged; the rest still counts. orch fills each change batch's `bugs` with the folded bugs of its candidates. `bug_batches`, `triage` and `overlaps` also come only from the bug step. See [Result fields of the bug step](../extending.md#result-fields-of-the-bug-step).

The shortlist step (`ranker-shortlist.md`, ADR-0120) writes `shortlist` (an ordered list of candidate ids, at most 20) and `groups` (a list of `name`, `candidates`, `reason`). Unknown, blocked and duplicate ids are dropped with a log line.

The final step's result (`ranker.md`) is read only for `batches` and `housekeeping`. Its `bugs`, `bug_batches`, `triage`, `overlaps` and each batch's `bugs` are ignored with one log line, so an older custom `ranker.md` that still asks for them keeps working.
